GATE FAILED

# Cloud gate, RR-102/103/106/119/123/124/128 (`rr-bug-engine-optout`), round 5

Tip judged: `30a7468` (merge of origin/main into the branch). Base: `origin/main` (the branch is 0 commits behind main; the earlier parent `rr-16-scheduler` is now in main). Diff judged: `git diff origin/main...HEAD`.
Fix commit this round: `6566683` "RR-119 The stop clause must be the stop and nothing else" (`app/engine/consent.py`, `tests/test_rr_engine_bugs_optout.py`). Merges `771194e`, `3e09e21`, `30a7468` have no conflict resolutions (`git show --remerge-diff` is empty).

Claude-mode demo_check and llm_smoke were **not** run here: this VM has no Anthropic key. A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Round-4 finding 1 (RR-119 stop clause that names a channel/person), 7 engine probes + 5 over HTTP | **Fixed**: all 7 return `wants_to_renew = False`; over HTTP from `reminded` each opts out at once ("Done. You will not get renewal messages…"), no confirm card, no price card |
| RR-119 plain mixed message (`dont send me reminders, I will renew now. what is the price?`) over HTTP | Still correct: not opted out, confirm card + price card, `quotes_shown` |
| RR-102 over HTTP (after first reminder: `sold`, `renewed_elsewhere`, `snooze:3d`, `change_cover`, `cover:no_zero_dep`; at `payment_pending`: `not_my_car`, `remind_later`) | Pass: each refused, audited `unknown_tap` "not on the last card"; state unchanged; open link line at `payment_pending` |
| RR-106 over HTTP (Isha, "talk to a person") | Stopped line only to the owner; `handoff_raised` "owner is opted out and asked for a person" on the console |
| RR-128 over HTTP (Farah closed, `STOP for now, message me next week`) | Confirm card offered (`opt_out_confirm_offered`), no policy details, not opted out |
| Step 1: files outside the list | Same set as round 4 (finding 5 below); nothing new this round. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` |
| Step 2: full no-key suite (`env -u ANTHROPIC_API_KEY … pytest -q`) | **4 failed, 6604 passed** in 225 s. All 4 in `tests/test_rr18_cloud_send.py` (finding 1). No ui_smoke/Chrome failures |
| Same 4 tests on `origin/main` | 49/49 pass in `tests/test_rr18_cloud_send.py` on a `git archive origin/main` copy, so the branch breaks them |
| `tests/test_hygiene.py` alone | 35 passed |
| Touched test files (`test_rr_engine_bugs_optout`, `test_rr23_opt_out`, `test_engine`, `test_engine_more`, `test_golden_set`) | 1342 passed |
| Step 3: simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway code) | **15/15** passed. Server stopped; nothing left listening on 4650-4699 or 4300 |
| Step 4: new tests vs base | `tests/test_rr_engine_bugs_optout.py` on an `origin/main` copy: 97 failed, 62 passed. All RR-102, RR-106, RR-119, RR-124, RR-128 and the round-5 tests fail on base. The 62 that pass on base pin behaviour that should stay the same (the eight RR-103 phrases opt out, renew-elsewhere keeps the stop, and so on) |
| Step 4: adversarial (RR-119 `_is_plain_stop`, 25 more engine inputs) | All safe. A stop clause with any extra word (`now acko`, `from you`, `me from you`, `dnd acko`, `sending messages acko`), a wish clause with a channel after `-`, `;`, `(…)`, `:`, a newline, or `and acko too`, and a price question naming a channel (`how much on acko`, `what is the price on acko`) all keep the stop. Plain stop + plain wish (`leave me alone`, `opt me out`, `remove my number`, `stop texting me thanks`) still asks |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | Clean (tree `ae4515a`), no conflicts |

## Findings

1. **(important; new this round, caused by merging main) The RR-124 wording change breaks the approved Cloud API templates from RR-18. Real `renewal_first` and `renewal_last_week` reminders are refused on the WhatsApp Cloud channel.**
   - `app/channel/templates.py` (`_renewal_first`, `_renewal_last_week`) drops "Your policy expires on {date}; cover ends on that date."
   - `app/channel/whatsapp_cloud.py` `TEMPLATE_SPECS` (lines 434 and 452, merged from main by RR-18) still holds that sentence as the approved Meta wording, and matches word for word.
   - `match_template` therefore raises `ChannelRefused("The message does not match the approved template wording for renewal_first, so it is not sent.")`.
   - Failing on the branch, passing on main:
     - `tests/test_rr18_cloud_send.py::test_a_reminder_outside_the_window_goes_as_the_approved_template`
     - `::test_every_pilot_template_matches_its_cloud_wording[renewal_first-…]`
     - `::test_every_pilot_template_matches_its_cloud_wording[renewal_last_week-…]`
     - `::test_a_paused_template_is_not_sent_until_it_is_approved_again`
   - The simulated demo does not show this, because it never uses the Cloud channel.
   - `whatsapp_cloud.py` is not on the writer's list. Changing an approved Meta template's body also needs the template to be submitted and approved again. The orchestrator has two options:
     - (a) Add `app/channel/whatsapp_cloud.py` `TEMPLATE_SPECS` (and `tests/test_rr18_cloud_send.py` if needed) to this scope. Record that both templates must be submitted to Meta again before the pilot.
     - (b) Revert RR-124 on this branch and move it to a later change that updates the templates, the Cloud specs and the register together.

2. **(important, carried, unchanged) RR-103: the founder decision is recorded only by the writer, in files outside scope.**
   - `f0883a3` and `8407b2f` move the eight phrases to outcome 1 in `docs/PRD.md` 4.8. They also rewrite R-6 and `docs/KNOWN_ISSUES.md` item 22.
   - The brief forbids `docs/**`, and the gate rules say not to touch KNOWN_ISSUES.
   - No other record confirms the decision. The behaviour is unchanged: all eight phrases opt out at once.
   - This closes if the orchestrator confirms the decision and allows these edits. Otherwise the doc edits come out and the eight phrases get the confirm card.

3. **(low, carried) RR-106: the decision is unconfirmed.** Both a typed request and the tap raise a console-only handoff (checked again over HTTP). Only the writer's commit records the decision. Not blocking on its own.

4. **(low, carried; a scope blocker, not the writer's fault) RR-123 is unchanged.** `optout.confirm`, `optout.confirm_lapsed` and `optout.confirm_closed` (`app/engine/cards.py` lines 185-195) still say "To start them again, contact <dealer>". The stopped line says "reply START or contact …". `cards.py` is not on the writer's list, so the orchestrator must add it to a later scope.

5. **(nit; scope, carried; accept or reject and state it in the PR)** These files are outside the list. Nothing in this round added to them.
   - `app/seed.py`: Farah's `closed_sold` journey taps **Remind me later** before **Sold**.
   - `tests/golden/*.json`: 28 cases gain a remind step.
   - `docs/compliance/template-register.md`, regenerated for the RR-124 wording. With finding 1, this register now disagrees with the Cloud `TEMPLATE_SPECS`.
   - Many existing tests are adjusted (listed in round 3).

Round-4 finding 1 is **closed**.

## Doc lines for the orchestrator

- KNOWN_ISSUES (if RR-124 ships): "The first and last-week reminder bodies changed (RR-124). Both WhatsApp templates (`renewal_first`, `renewal_last_week`) must be submitted to Meta again, and `app/channel/whatsapp_cloud.py` `TEMPLATE_SPECS` must be updated to match, before any Cloud send."
- PRD 4.8 / R-6 (if the RR-103 decision is confirmed): the eight phrases are outcome 1 (opt out at once). The writer's text in `docs/PRD.md` can stand once approved.
- Later scope: RR-123 needs `app/engine/cards.py` `optout.confirm*` lines to give the same restart instruction as `optout.stopped`.
