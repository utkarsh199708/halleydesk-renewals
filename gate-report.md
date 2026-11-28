GATE FAILED

# Cloud gate: rr-bug-engine-optout, round 3

- Change: `origin/rr-bug-engine-optout` at `8ab39e4`, stacked on `origin/rr-16-scheduler` at `0b08486`. The merge base equals the parent tip, so the branch is up to date with its parent.
- Diff judged: `git diff origin/rr-16-scheduler...HEAD`. Round-3 fix commits: `92ea40f`, plus the merge commit `8ab39e4`, which also changes behaviour (see finding 6).
- Not run here: the Claude-mode demo_check and llm_smoke. There is no Anthropic key in this VM, and a separate local step runs them. Everything below ran with `env -u ANTHROPIC_API_KEY`.

## Results

| Check | Result |
|---|---|
| Files outside the writer's list | `app/seed.py`, `docs/PRD.md`, `docs/KNOWN_ISSUES.md`, `docs/compliance/template-register.md`, `tests/golden/*.json` (6 files), and existing tests (listed in finding 6). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| Full no-key pytest (run because the fix touched files outside the list) | **5592 passed**, 0 failed, 151 s. The ui_smoke tests passed too. |
| `tests/test_hygiene.py` on its own | 35 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**. Server stopped; nothing listens on 4300 or 465x. |
| New tests against base (`git archive origin/rr-16-scheduler` plus the branch's `tests/test_rr_engine_bugs_optout.py`) | 65 failed, 57 passed on base. 122 passed on the branch. The key RR-102, RR-106, RR-119, RR-124 and RR-128 tests fail on base. |
| Re-probe of round-2 finding 1 (RR-102) | **Fixed** (details below) |
| Re-probe of round-2 finding 2 (RR-103 docs) | **Unchanged**, still open |
| Re-probe of round-2 finding 3 (RR-119) | **The listed cases are fixed**; a narrower gap remains (finding 3) |
| Re-probe of round-2 finding 4 (RR-106 tap) | **Fixed**; the decision is still unconfirmed |
| Re-probe of round-2 finding 5 (RR-123) | Unchanged (out of scope) |
| Re-probe of round-2 finding 6 (nit) | The last-week reminder is fixed; the close_renewal note is still to go in the PR |
| Adversarial probes (HTTP `/api/sim/conversations/{id}/inbound`) | 3 to 20 per rule. A new regression in the last-card rule (finding 1). |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `42812f0`) |

### Re-probes of the round-2 findings (branch vs base, same HTTP path)

- **RR-102 (round-2 finding 1): fixed.** After Rohan's first reminder, these taps are each refused and audited as `unknown_tap`, and the renewal does not move:
  - `sold`, `renewed_elsewhere`, `snooze:3d`, `change_cover`, `cover:no_zero_dep`, `compare`, `see_all`, `help_me_choose`, `confirm_pay`, `stop_confirm:yes|no` (sent as a button) and `choose:zzz`.
  - At `quotes_shown` and `insurer_chosen`, an old `not_my_car`, `sold`, `renewed_elsewhere` or `snooze:3d` is refused the same way. On base each of these closed or snoozed the renewal.
  - At `payment_pending` they get the open-link line, and the payment stays `pending`.
  - These still work from any card: `remind_later` (PRD 4.8 outcome 4) and `talk_to_person` (PRD 4.1 rule 5). `see_options`, `compare`, `see_all` and `help_me_choose` work once they were on any card of the conversation.
  - The full rule with named exemptions is the first of the two resolutions round 2 offered, so this finding closes on behaviour.
- **RR-119 (round-2 finding 3): the listed cases are fixed.** All nine round-2 phrases now opt out at once (`opted_out_at` set), as on base, and so does the control `remove my number, i will renew later`. On a closed renewal, `stop messaging me, I will renew now` opts out at once. At `payment_pending`, the mixed message opts out (safe). The ticket's repro (`dont send me reminders, I will renew now. what is the price?`) gets the confirm card and the price card, and nothing is stopped.
- **RR-106 (round-2 finding 4): fixed.** An opted-out owner who taps **Talk to a person** now gets the stopped line word for word, with a console-only `handoff_raised` (handled_by `operator`). Typing "talk to a person" or "call me" works the same way. A second request raises no second handoff. At `payment_pending` the payment stays `pending`.
- **RR-128: works.** On a closed renewal, `STOP for now, message me next week` gets the confirm card and opts nobody out, and a plain `STOP` still opts out.
- **RR-124: works.** The first reminder and the last-week reminder now state the end date once.

## Findings

1. **(important, new in this round) The last-card rule treats the confirm card, the refusal card and the Remind me later list as "the last card". The card the owner is actually on then stops working.**

   `last_card_taps` (`app/engine/conversation.py`, added in `92ea40f`) takes the most recent outbound messages with buttons or rows as the last card. Three ordinary replies count as a card:
   - the refusal itself (`cards.unknown_option`, buttons `see_options` and `talk_to_person`);
   - the opt-out confirm card;
   - the Remind me later list.

   The next real tap is then refused as `unknown_tap`. Probed over HTTP; base accepted every one of these:
   - `insurer_chosen`: tap a stray `sold` (refused, correctly), then **Confirm and pay** from the summary card → refused.
   - `insurer_chosen`: tap **Remind me later** (exempt), then **Confirm and pay** → refused.
   - `insurer_chosen`: type `I don't want these messages anymore` → confirm card → tap **No, keep them** ("You will keep getting renewal messages") → **Confirm and pay** → refused.
   - The RR-119 mixed message at `insurer_chosen`, then **No, keep them**, then **Confirm and pay** → refused.
   - `reminded`: tap a stray `sold`, or answer the confirm card with **No**, then **Not my car** from the reminder → refused. The owner of a number that changed hands can no longer close the renewal by tap.
   - `quotes_shown`: a stray `snooze:3d`, or **No, keep them**, then **Change cover** → refused.

   So one stale tap, which is the very case RR-102 is about, also disables the card the owner is on. The only way back is **View policy details** and choosing again. None of the new tests covers a valid tap after one of these replies, and demo_check does not reach this path.

   Fix direction (for the writer): leave the refusal, the confirm card and its answer out when finding the last card, or keep the journey card offered until a new journey card replaces it. Add tests for each sequence above.

2. **(important, carried, unchanged) RR-103: the founder decision is still claimed and recorded only by the writer, in files outside scope.**
   - `f0883a3` and `8407b2f` still move the eight phrases to outcome 1 in `docs/PRD.md` 4.8.
   - They still rewrite R-6 and `docs/KNOWN_ISSUES.md` item 22.
   - The brief forbids `docs/**` and the gate rules say not to touch KNOWN_ISSUES.
   - `git log --all --grep RR-103` still finds only the writer's commits. The round-3 commit says nothing new about RR-103.
   - The behaviour is unchanged: all eight phrases opt out at once.

   This closes if the orchestrator confirms the decision and that the writer may make these edits. Otherwise the doc edits come out and the eight phrases get the confirm card.

3. **(medium, narrowed from round-2 finding 3) RR-119: the allowlist checks only the clause with the wish to renew. Another channel or person named in a different clause still loosens a clear stop.**

   `wants_to_renew` matches one clause against `_WANTS_TO_RENEW` and checks the whole message only against the `_ELSEWHERE` denylist. Words such as "through", "on <app>", "from my agent", "my brother" and "not with you" are not on that list.

   Each message below opts out at once on base. On the branch each gets the confirm card **and the full price card**, moves to `quotes_shown`, and is not opted out:
   - `stop messaging me. I will renew. Acko is cheaper`
   - `stop messaging me. I will renew. on acko`
   - `unsubscribe. I will renew now. through policybazaar`
   - `stop messaging me, I will renew now, on policybazaar`
   - `stop messaging me, I will renew now!! from my agent`
   - `stop messaging me, I will renew. my brother will do it`
   - `stop msgs, I will renew now, just not with you`

   The same message as one clause (`stop messaging me, i will renew now via acko`) opts out correctly. The stop is not lost, since the card's **Yes** still opts out. But the owner gets a price list after asking us to stop, which the tickets say must not happen without a founder decision.

   Accepted as intended (the wish is to renew with us): `stop sending messages, I want to renew`, `unsubscribe, I'll renew with you`, `band karo, renew karna hai`. Borderline, for the orchestrator to judge: `stop messaging me, I am renewing`.

   Suggested rule: every other clause must be the stop itself or a question about the renewal, otherwise keep the stop.

4. **(low, carried) RR-106: the behaviour is now consistent; the decision is still unconfirmed.** Typed requests and the tap both raise a console-only handoff. Only the writer's commit records the decision; the orchestrator should confirm it. Not blocking on its own.

5. **(low, carried; a scope blocker, not the writer's fault) RR-123 is unchanged.** The first opt-out confirmation says "To start them again, contact <dealer>". The later stopped line says "reply START or contact …". The strings `optout.confirm`, `optout.confirm_lapsed` and `optout.confirm_closed` are in `app/engine/cards.py`, which is not on the writer's list. The orchestrator must add it to a later scope.

6. **(nit; scope, to accept or reject and to state in the PR)**
   - Files outside the list, which the writer says are "allowed by the orchestrator's defaults" (I found no record of that):
     - `app/seed.py`: Farah's `closed_sold` journey now taps **Remind me later** before **Sold**, so the seeded chat shows an extra list. `docs/demo-script.md` does not mention Farah.
     - `tests/golden/*.json`: 28 cases gain a remind step before the first tap.
     - `docs/compliance/template-register.md`, regenerated for the RR-124 wording.
     - Existing tests: `test_channel`, `test_engine`, `test_engine_more`, `test_golden_set`, `test_review_fixes`, `test_rr129_renewed_elsewhere`, `test_rr14_cover_taps`, `test_rr15_help_me_choose`, `test_rr16_quiet_queue`, `test_rr16_snooze`, `test_rr23_opt_out`, `test_rr74_languages`, `test_rr74_remembered`, `test_rr85_self_service`, `test_rr94_utility_wording`, `test_verify_fixes`.
   - Merge commit `8ab39e4` changes behaviour beyond resolving the conflict: it adds `EARLIER_CARD_TAPS`. It should be described in the PR as a change, not as a merge.
   - Existing tests (`test_engine`, `test_review_fixes`, `test_verify_fixes`) now close renewals through `conversation.close_renewal` instead of an owner tap. State this in the PR.
   - The kind of a tap is checked only for confirm-card rows: `not_my_car` sent as a `list` tap is accepted. This is minor.

## Doc lines the orchestrator should add

- KNOWN_ISSUES (orchestrator to write; the writer must not):
  - "A tap counts only when its id was on the last card sent (RR-102). Remind me later and Talk to a person work from any card. View policy details, Compare, See all, Help me choose and Choose rows work from any card of the conversation. Any other off-card tap gets 'Sorry, that option is not available right now', or the open-link line while a payment is open."
  - Once finding 1 is fixed: "After that reply, the owner's current card still works."
- Decision log: record the RR-103 decision (finding 2) and the RR-106 console-only handoff decision (finding 4), or reject them.
- Scope for a later round: `app/engine/cards.py` `optout.confirm*` strings for RR-123.
