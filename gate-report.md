GATE FAILED

# Gate report: rr-bug-engine-optout, round 7

Tip checked: `901a560` (detached at `origin/rr-bug-engine-optout`). Base: `origin/main` `c45c29d`, which is an ancestor of the tip. `origin/rr-16-scheduler` is also an ancestor.

**What changed since round 6 (`e308356`).** Nothing in the writer's own work. The new commits are:
- two merges of `origin/main`;
- `bd0d07e`, which reads sources as UTF-8 in `tests/eval/test_providers_guards.py`. Main already has the same fix (`12d2d71`), so that file is not in the branch diff.

The branch diff against main is byte-for-byte the same as in round 6. The only difference is a shifted hunk offset in `docs/KNOWN_ISSUES.md`.

**Why it failed.** The only blocker is finding 1, the RR-103 founder decision, which is still unconfirmed. The writer has no code to change for it; the orchestrator has to close it. Everything else is low or a nit.

**Not run here.** This VM has no Anthropic key, so the Claude-mode demo_check and llm_smoke were not run. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`) | 28 files, the same as round 6. Outside the list: `app/seed.py`, `docs/PRD.md`, `docs/KNOWN_ISSUES.md`, `tests/golden/*.json` (6 files). None of these are touched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`. `app/channel/templates.py` matches main. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 … pytest -q -p no:cacheprovider`) | **7015 passed**, 0 failed, 0 errors, in 239 s. Run in full because this is round 7. No real-Chrome failures. |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway code) | **15/15 passed**. The server was stopped afterwards. Nothing listens on 4651 or 4300. |
| 4a. `tests/test_rr_engine_bugs_optout.py` against a `git archive origin/main` copy | 95 failed, 62 passed. The 62 that pass are guards that a stop is still a stop. |
| 4b. The same file on the branch | 157 passed |
| 4c. Adversarial HTTP probes (`/api/sim/conversations/{id}/inbound`) | About 55 inputs, listed below |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `3231251`), no conflicting files |

### Re-check of each previous finding (the original probes, run again over HTTP)

1. **RR-103: still open, unchanged.** All 8 phrases still opt Rohan out at once after the first reminder. Each got "Done. You will not get renewal messages…" and set `opted_out_at`:
   - `stop ?`, `remove my number ?`, `Unsubscribe?`, `Stop sending messages?`
   - `band karo kya?`, `stop messaging me before I report you`, `don't message me unless I ask`, `do not contact me until I say so`

   The edits to `docs/PRD.md` 4.8 and R-6, and to `docs/KNOWN_ISSUES.md` item 22, are still on the branch. No orchestrator confirmation came with this round.
2. **RR-106: works; the decision is still unconfirmed.** Isha (opted out) typed `talk to a person`, `I want to speak to a human` and `agent please`, then tapped `talk_to_person`.
   - Each got only the stopped line: "Messages are stopped for this number. To start them again, reply START or contact Demo Motors Baner…".
   - Exactly one `handoff_raised` was written ("owner is opted out and asked for a person"). `handled_by` became `operator`, and `needs_person` was pushed to v2.
3. **RR-123: unchanged, because the file is outside scope.**
   - Nikhil typed `no more msgs pls` and got "…To start them again, contact Demo Auto Group (sample dealer)."
   - His next message got "…reply START or contact Demo Auto Group…".
4. **RR-124: deferred, not fixed.** The first reminder to Rohan still says "…ends on 29 Dec 2026, in 30 days." and then "Your policy expires on 29 Dec 2026; cover ends on that date."
5. **RR-119: the allowlist still needs punctuation between the clauses.**
   - These two still opt out at once and drop the wish to renew: `dont send me reminders but I will renew now` and `no more reminders please but I want to renew. price?`.
   - The punctuated forms get the confirm card and then the price card, and stop nothing: `dont send me reminders, I will renew now. what is the price?` (Rohan and Kabir) and `stop reminders. I want to renew. price?`.
6. **Out-of-scope edits: unchanged.** These are the `app/seed.py` Farah journey, `tests/golden/*.json`, and the adjusted existing tests.

Nothing new is outside scope this round.

### Adversarial probes (HTTP, simulated mode)

- **RR-102, Rohan after the first reminder.** Every tap below was refused with "Sorry, that option is not available right now". Each wrote `unknown_tap`, and none closed the renewal, set a snooze or opted him out:
  - list taps: `sold`, `renewed_elsewhere`, `snooze:3d`, `cover:no_zero_dep`, `choose:sbi_general`, `stop_confirm:yes`
  - button taps: `change_cover`, `confirm_pay`, `See_Options`, `remind_later ` (trailing space), `snooze:1d`, `../see_options`
  - `stop_confirm:yes` as a button was refused as "a confirm-card row tapped as a button"
  - an empty id got a 422
- **RR-102, the offered taps still work:** `see_options`, `remind_later`, `not_my_car`, and `talk_to_person` (allowed from any card).
- **RR-102 at `payment_pending`.** Old-card `not_my_car`, `see_options`, `remind_later`, the earlier `choose:` row and `sold` each got the "A payment link … is already open" line. The renewal stayed `payment_pending`, with no `closed_reason`.
- **RR-119, also tried:**
  - These got the confirm card and stopped nothing: `STOP. what is the price?`, `stop sending reminders!! I will renew now, price?`, `unsubscribe, i want to renew`.
  - These opt out at once, which is the safe direction: `stop reminders, I renewed elsewhere` and `stop reminders, i will renew now with acko`.
  - After `stop_confirm:no`, a later tap on the old `stop_confirm:yes` is refused and stops nothing.
- **RR-128, Farah (closed).**
  - These got the confirm card: `STOP for now, message me next week`, `stop for now`, `Stop, talk next month`, `stop please, until next year`.
  - Plain `STOP` and `Stop.` still opt out at once.
  - A list tap on `stop_confirm:yes` after the confirm card opts her out.

## Findings

1. **(important, carried, unchanged) RR-103: the founder decision is recorded only by the writer, in files outside scope.**
   - `f0883a3` and `8407b2f` move the eight phrases to outcome 1 in `docs/PRD.md` 4.8 and rewrite R-6 and `docs/KNOWN_ISSUES.md` item 22.
   - The brief forbids `docs/**`, and the gate rules forbid touching KNOWN_ISSUES.
   - All eight phrases still opt out at once (probed again above).
   - This closes when the orchestrator confirms the decision and allows these doc edits. Otherwise the doc edits come out and the eight phrases get the confirm card.
   - The writer has no code to change. This is the only item blocking the gate.
2. **(low, carried) RR-106: the decision is unconfirmed.** A console-only handoff with no extra owner message works for both a typed request and the tap. Only the writer's commit records the decision. Not blocking on its own.
3. **(low, carried; a scope blocker, not the writer's fault) RR-123 is unchanged.**
   - `optout.confirm`, `optout.confirm_lapsed` and `optout.confirm_closed` in `app/engine/cards.py` still say "To start them again, contact <dealer>".
   - The stopped line says "reply START or contact …".
   - `cards.py` needs to be added to a later scope.
4. **(low, carried) RR-124 is deferred, not fixed.** The first reminder still states the end date twice.
   - The PR must list RR-124 as not done.
   - It needs a later change that updates `templates.py`, `whatsapp_cloud.py` `TEMPLATE_SPECS` and the register together, and resubmits both templates to Meta.
5. **(nit, carried) RR-119: the wish-to-renew allowlist needs punctuation between the clauses.**
   - `dont send me reminders but I will renew now` and `no more reminders please but I want to renew. price?` opt out at once.
   - This fails in the safe direction. Accept it as is, or record it for a later change.
6. **(nit, carried; accept or reject in the PR) Out-of-scope edits from earlier rounds:**
   - `app/seed.py`: Farah's `closed_sold` journey taps Remind me later before Sold.
   - `tests/golden/*.json`: 28 cases gain a remind step.
   - The adjusted existing tests listed in round 3.
7. **(nit, new observation; plausible, not a regression) Only confirm-card rows are checked for the kind of tap.**
   - Example: `see_options`, offered as a button on the first reminder, is accepted when sent as a list tap.
   - The id was on the last card, so nothing that wasn't offered gets acted on.
   - The ticket's finding-8 note covers only confirm-card rows. Record it for later if the kind should match for every row.

## Doc lines for the orchestrator to add

- If the RR-103 decision is confirmed, record it in the founder decision log:
  - "RR-103: the eight PRD 4.8 phrases (`stop ?`, `remove my number ?`, `Unsubscribe?`, `Stop sending messages?`, `band karo kya?`, `stop messaging me before I report you`, `don't message me unless I ask`, `do not contact me until I say so`) are clear instructions and opt out at once (outcome 1)."
  - Then accept the branch's edits to PRD 4.8, R-6 and KNOWN_ISSUES 22.
- If the RR-106 decision is confirmed: "RR-106: an opted-out owner who asks for a person gets only the stopped line; a console-only handoff is raised once."
- Follow-ups:
  - RR-123: add `app/engine/cards.py` to the scope so all three confirmations say "reply START or contact …".
  - RR-124: change the template, `TEMPLATE_SPECS` and the register together, then resubmit to Meta.
