GATE FAILED

# Cloud gate: rr-bug-engine-optout (RR-102, 103, 106, 119, 123, 124, 128), round 2

Tip gated: `8407b2f` (detached at `origin/rr-bug-engine-optout`). Diff: `git diff origin/rr-16-scheduler...HEAD`. The base `origin/rr-16-scheduler` (`6dcfb6a`) is an ancestor of the tip, so the branch is up to date with its base.
Fix-round commits since round 1: `f0883a3` (RR-103, RR-106) and `335c651` (RR-119), plus the merge `8407b2f`.
Claude-mode demo_check and llm_smoke were **not run here**: this VM has no Anthropic key. The separate local step must run them, and should also probe the RR-119 wordings in finding 3.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat`) | **Out of scope:** `docs/PRD.md` (+3/-3) and `docs/KNOWN_ISSUES.md` (item 22), both from `f0883a3`. The writer's brief forbids `docs/**`. Everything else is on the writer's list. Not touched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | 4270 passed, 0 failed (95 s). The ui_smoke tests passed too. |
| `tests/test_hygiene.py` on its own | 35 passed |
| Touched and importing tests (new file, test_engine, test_review_fixes, test_rr94, test_verify_fixes, test_rr23_opt_out, test_consent) | 1651 passed |
| New tests against a `git archive origin/rr-16-scheduler` copy | 38 fail on base, 38 pass. The failures cover the key RR-102 (payment step), RR-119, RR-124, RR-128 and RR-106 cases. The RR-103 tests pass on base because they pin base behaviour. |
| Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway code | **15/15 passed**. Server stopped. Nothing listened on 4300. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0, no conflicts) |
| Probes: 65 cases through `POST /api/sim/conversations/{id}/inbound`, run on branch and base | See the findings below |

## Round-1 findings, re-probed

| # | Round-1 finding | Now |
|---|---|---|
| 1 | RR-102: off-card taps act outside the payment step | **Still reproduces, unchanged** (finding 1) |
| 2 | RR-103: the eight phrases | Code unchanged (all eight still opt out at once). The writer recorded a "founder decision: the PRD follows the code" **by editing the PRD and KNOWN_ISSUES itself** (finding 2) |
| 3 | RR-119 loosens clear stops | The four listed wordings now opt out at once, as on base. **Other wordings of "renew, not with you" still get loosened** (finding 3) |
| 4 | RR-119: the question is answered only for the test's wording | **Fixed.** All four wordings now get the confirm card and then the standard price card, built in code. No "I have not stopped anything" and no "didn't follow" |
| 5 | RR-106: no decision | Implemented: a typed request raises a console-only handoff and the stopped line is unchanged. The decision is unconfirmed and the tap path differs (finding 4) |
| 6 | RR-123: scope blocker (`app/engine/cards.py`) | Unchanged, still blocked on scope (finding 5) |
| 7 | Nits | Still open (finding 6) |

## Findings

1. **(important) RR-102: the ticket's own repro still reproduces, and nothing changed in this round.** `LAST_CARD_STATES = ("payment_pending",)` is unchanged since round 1. Probes on the branch, all identical to base:
   - After Rohan's first reminder (the card offers `see_options`, `remind_later`, `not_my_car`):
     - `sold` closes the renewal (closed_reason `sold`).
     - `renewed_elsewhere` closes it.
     - `snooze:3d` sets snooze_until to 28 Nov.
     - `change_cover` shows the cover card.
     - `cover:no_zero_dep` re-prices and moves the renewal to `quotes_shown`.
   - At `quotes_shown`, an old `not_my_car` closes the renewal and an old `snooze:3d` snoozes it.
   - At `insurer_chosen`, an old `not_my_car` or `sold` closes the renewal and an old `snooze:3d` snoozes it.

   No `unknown_tap` is audited in any of these. Only at `payment_pending` are they refused, which works (`unknown_tap`, fixed open-link line).

   The code docstring still says that widening the rule "needs those changed first (RR-102 report)". PRD 4.8 outcome 4 names only **Remind me later**. Resolve it one of two ways: apply the full rule with a named exemption for `remind_later` (and any other rows the PRD lets work at any time), or have the orchestrator record a decision that narrows RR-102 to the payment step. `test_rr102_a_closure_tap_before_the_payment_step_still_closes` still taps `not_my_car`, which *was* on the reminder card, so it does not cover the off-card gap.

2. **(important) RR-103: the founder decision is claimed and recorded only by the writer, in files outside scope.** `f0883a3` says "founder decision: the PRD follows the code" and does three things:
   - moves the eight phrases from outcome 3 to outcome 1 in `docs/PRD.md` 4.8;
   - rewrites R-6 in `docs/PRD.md`;
   - rewrites `docs/KNOWN_ISSUES.md` item 22.

   The brief forbids `docs/**`. Round 1 said the decision must be recorded by the orchestrator. I found no record of such a decision anywhere else (`git log --all --grep RR-103` and `git grep` on main and the base turn up only this commit). The behaviour is unchanged from base: all eight phrases opt out at once (audit `opted_out`, no confirm card), and `REVIEW_STOPS` plus the new `EIGHT` tests pin this.

   If the orchestrator confirms the decision and that the writer may make these doc edits, this finding closes. Otherwise the two doc edits must come out, and RR-103 must follow the PRD as written (the confirm card).

3. **(medium) RR-119 still loosens clear stops that base honoured at once. The new `_ELSEWHERE` denylist covers only the round-1 wordings.** Each message below was probed in the reminded state. On base each opts out at once. On the branch each gets the confirm card **and the full price card**, and the renewal moves to `quotes_shown`:
   - `stop messaging me, I will renew via policybazaar`
   - `unsubscribe, I am renewing through my agent`
   - `stop texting me, I'll renew from Acko`
   - `dont send me reminders, I will renew at the bank`
   - `stop messaging me, I will renew next year`
   - `stop sending me messages, I will renew online`
   - `leave me alone, I'll renew it at my local agent`
   - `stop messaging me. I will renew it on Acko app`
   - `unsubscribe me, I will renew in March`

   None of these says the owner will renew with us. So an owner who asked us to stop gets a price list and is not opted out.

   **Also on a closed renewal:** `stop messaging me, I will renew now` opts out at once on base. On the branch it gets the confirm card and then "This renewal is closed, so that option is no longer available." A closed renewal cannot be renewed, so the wish to renew is moot, yet the clear stop is still loosened.

   The RR-103 and RR-128 tickets both say "do not loosen a stop that is already safe without a founder decision". A list of "elsewhere" words cannot close this gap. The reading of a wish to renew needs to be an allowlist (for example "with you", or "now/today" with nothing that names another channel or time), or limited to states where renewing is possible.

   Controls that behave as before: `remove my number, i will renew later` opts out. `stop spamming me, I want to renew with Digit` and `stop, I'll renew with my brother's agent` get the card on base too, so they are not regressions.

4. **(low) RR-106: the decision is unconfirmed, and the tap path is inconsistent.** An opted-out owner who **types** "talk to a person", "call me", "agent please" or "I want to speak to someone" now gets the stopped line, word for word. A console-only handoff is raised (`handoff_raised`, reason "owner is opted out and asked for a person", handled_by `operator`, shown under Needs a person). This works. At `payment_pending` the handoff also pauses the open link, and the payment stays `pending`.

   An opted-out owner who **taps** the **Talk to a person** button gets the stopped line and **no handoff**. PRD 4.1 rule 5 says the owner can reach a person at any time, and the tap is the most direct way to ask. The ticket asked for a decision. Only the writer's commit records one, so the orchestrator should confirm it.

5. **(low, carried over: scope blocker, not the writer's fault) RR-123 is unchanged.** The first opt-out confirmation still says "To start them again, contact Demo Motors Dwarka (sample dealer)." The later stopped line says "reply START or contact …". The strings are `optout.confirm`, `optout.confirm_lapsed` and `optout.confirm_closed` in `app/engine/cards.py` (lines 185–198). That file is not in the writer's list, so the orchestrator must add it to a later round's scope.

6. **(nit) Carried over, to state in the PR.**
   - `_renewal_last_week` (`app/channel/templates.py:301`) still says "Your policy expires on …; cover ends on that date." straight after the "ends on … in N days" sentence. This is a follow-up outside the RR-124 wording.
   - Four existing tests now close a `payment_pending` renewal through `conversation.close_renewal` instead of an owner tap. No owner tap path closes a renewal at `payment_pending` any more.
   - A confirm-card row sent as a button (`stop_confirm:yes`, kind `button`) opted the owner out on base. It is now refused as `unknown_tap`. This is RR-102 finding 8, as intended. The row tapped as a list still opts out.

## RR-128 probes (pass)

On a closed renewal these four now get the confirm card, with no policy details. On base each was swallowed by the closed line:
- `STOP for now, message me next week`
- `stop for a few days`
- `STOP until next week`
- `please stop for now`

These are unchanged from base:
- A plain `STOP` on a closed renewal still opts out.
- `not today` keeps the closed line.
- `Stop. Message me next week` gets the card.
- On a live renewal, `STOP for now, message me next week` still gets the break reply.

## Doc lines for the orchestrator

- Before merge, decide RR-103 and record the decision outside the writer's branch. Then either keep or revert the writer's `docs/PRD.md` 4.8 and R-6 edits and the `docs/KNOWN_ISSUES.md` item 22 edit.
- Decide RR-102's scope: the full last-card rule with a `remind_later` exemption, or the payment step only. Record it. If narrowed, add a line to KNOWN_ISSUES that older closure, snooze and cover taps still act before the payment step.
- Confirm the RR-106 console-only handoff, and whether the **Talk to a person** tap from an opted-out owner should raise it too.
- Add `app/engine/cards.py` (`optout.confirm*`) to a later round for RR-123.
- Optional follow-up: the repeated end date in `_renewal_last_week`.
