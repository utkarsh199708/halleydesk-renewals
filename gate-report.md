GATE FAILED

# Gate report: rr-bug-engine-optout, round 4

- Branch tip: `771194e` (merge of origin/main into the branch; fix commit `adfa4ee`).
- Base: `origin/main` (`7e22b31`). The parent `rr-16-scheduler` is merged into main, so `git diff origin/main...HEAD` is this change alone.
- Run in a cloud VM with no Anthropic key. The Claude-mode demo_check and llm_smoke were **not** run here; the separate local step runs them.
- The server ran only on 127.0.0.1:4651, with a temp DB under /tmp and a throwaway access code. It was stopped afterwards. Nothing listened on 4300.

## Results

| Check | Result |
|---|---|
| Finding 1 (RR-102: the overlay cards disabled the card the owner is on) | **Closed.** All 8 sequences from round 3 pass over HTTP. 9 more probes also pass: a stale tap stays refused after overlays. |
| Finding 2 (RR-103: the decision and doc edits come only from the writer) | **Open, unchanged.** `docs/PRD.md` 4.8 and R-6 and `docs/KNOWN_ISSUES.md` item 22 are still edited. `git log --all --grep RR-103` finds only `f0883a3` and `8407b2f`. |
| Finding 3 (RR-119: a clause naming another channel loosened a clear stop) | **Narrowed, still open.** All 7 round-3 probes now opt out. If the other channel or person is inside the stop clause itself, the stop is still loosened (5 of 5 probes). |
| Finding 4 (RR-106: the decision is unconfirmed) | Carried, low. Behaviour unchanged and consistent. |
| Finding 5 (RR-123: wording is out of scope) | Carried, low. `optout.confirm*` in `app/engine/cards.py` still says "contact …" without START. |
| Finding 6 (files outside the list) | Carried. The round-4 fix commit itself touched only listed files plus `tests/test_review_fixes.py` (an existing test). |
| `git diff origin/main...HEAD --stat` | 32 files. No change to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md` or `scripts/*`. Out of list: `app/seed.py`, `docs/PRD.md`, `docs/KNOWN_ISSUES.md`, `docs/compliance/template-register.md`, `tests/golden/*.json`. |
| Full no-key pytest (5839 tests) | **5839 passed** in 189 s; 0 failed, 0 errors (ui_smoke included; Chrome rendered in this VM) |
| `tests/test_hygiene.py` alone | 35 passed |
| Simulated demo_check, port 4651 | **15/15 passed** |
| New tests against base (`origin/main`) | `tests/test_rr_engine_bugs_optout.py`: 82 failed, 62 passed. The 62 are guards that base also passes, such as the round-4 "a valid tap still works after an overlay" tests. |
| New tests against the round-3 tip (`8ab39e4`) | 16 failed, 128 passed. These are exactly the new round-4 tests for findings 1 and 3, so they catch the regression. |
| Same file on the branch | 144 passed |
| `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0), no conflicts |

## Findings

1. **(medium; round-3 finding 3 narrowed again) RR-119: a stop clause that itself names another channel or person still loosens a clear stop.**

   `_other_clause_is_allowed` (`app/engine/consent.py`) accepts any clause for which `opt_out_intent(clause) == STOP`, whatever else that clause says. Only the wish clause has to be exact (allowlist). A clause that holds the stop *and* another channel or person therefore passes.

   On base, each message below opts out at once. On the branch, each gets the confirm card **and the price card**, moves to `quotes_shown`, and is not opted out. This was probed over HTTP from `reminded`:
   - `stop messaging me cuz acko is cheaper, i will renew`
   - `stop messaging me because policybazaar is cheaper, I will renew now`
   - `stop messaging me and use acko, I will renew`
   - `stop messaging me my brother will renew it, I will renew now`
   - `stop messaging me. i will renew now. what is the price. stop messaging me via acko`

   Two more return `wants_to_renew = True` at the engine level and were not run over HTTP:
   - `stop sending messages to my agent, I will renew now`
   - `stop messaging me i will ask my agent, i will renew now`

   These carry the same signal as `I will renew. Acko is cheaper` and `on acko`, which the writer's own round-4 tests pin as "keeps the stop". The only difference is the punctuation. As before, the stop is not lost, because **Yes** on the card opts out. But the owner gets a price list after asking us to stop.

   Suggested rule: a stop clause counts as allowed only when it is the stop and nothing else, for example when it matches the plain-stop phrase list exactly. Otherwise apply `_ELSEWHERE` plus a "names a channel or person" check to the stop clause too.

2. **(important, carried, unchanged) RR-103: the founder decision is recorded only by the writer, in files outside scope.**
   - `f0883a3` and `8407b2f` move the eight phrases to outcome 1 in `docs/PRD.md` 4.8. They also rewrite R-6 and `docs/KNOWN_ISSUES.md` item 22.
   - The brief forbids `docs/**`, and the gate rules say not to touch KNOWN_ISSUES.
   - No other commit or record confirms the decision.
   - The behaviour is unchanged: all eight phrases opt out at once.

   This closes if the orchestrator confirms the decision and allows these edits. Otherwise the doc edits come out and the eight phrases get the confirm card.

3. **(low, carried) RR-106: the decision is unconfirmed.** A typed request and the tap both raise a console-only handoff. Only the writer's commit records the decision. Not blocking on its own.

4. **(low, carried; a scope blocker, not the writer's fault) RR-123 is unchanged.** `optout.confirm`, `optout.confirm_lapsed` and `optout.confirm_closed` (`app/engine/cards.py` lines 185-195) say "To start them again, contact <dealer>". The stopped line says "reply START or contact …". `cards.py` is not on the writer's list, so the orchestrator must add it to a later scope.

5. **(nit; scope, to accept or reject and to state in the PR)** These files are outside the list. Nothing in this round added to them.
   - `app/seed.py`: Farah's `closed_sold` journey taps **Remind me later** before **Sold**.
   - `tests/golden/*.json`: 28 cases gain a remind step.
   - `docs/compliance/template-register.md`, regenerated for the RR-124 wording.
   - Many existing tests are adjusted (listed in round 3).

## What round 4 fixed (verified)

The last-card rule now treats these as overlays: the confirm card and its answer, the refusal line (`see_options` / `talk_to_person`), the Remind me later list and the open-link line. Their rows count, and so does the journey card under them. A new journey card still replaces the old one.

Probed over HTTP, all as expected:
- At `insurer_chosen`, **Confirm and pay** works after each of these: a stray `sold`, **Remind me later**, the confirm card answered **No**, and the RR-119 mixed message answered **No**.
- At `reminded`, **Not my car** works after a stray `sold` and after confirm-card **No**.
- At `quotes_shown`, **Change cover** works after a stray `snooze:3d` and after confirm-card **No**.
- Adversarial, still refused as `unknown_tap`:
  - the reminder's `not_my_car` after the prices card, then a stray `sold`, a confirm-card **No**, or Remind me later and a snooze;
  - `not_my_car` at `payment_pending` after a stray `sold`, a confirm-card **No**, or **Change** (the open-link line);
  - a confirm-card row tapped as a button.
- Adversarial clause probes on the round-3 shape that are now correct (they opt out): `… I will renew. Acko`, `- via acko`, `(acko)`, `& acko is cheaper`, `through acko`, `on acko`, `with acko`, `at the bank`, newline-separated `acko`. Allowed as intended: `… what is the price?`, `… ok`, `… how much`, `I'll renew with you`, `renew karna hai`.

Observation, not a finding: many journey replies offer only **View policy details** and/or **Talk to a person**, so they also count as overlays. Examples are `payment_open`, `payment_link_expired*`, `nothing_to_change_card`, the Help me choose reply and `no_assistant`. Under them the previous journey card stays offered. Every case I traced is state-guarded by its handler, and none re-opens a closure tap from a replaced card.

## Doc lines for the orchestrator

- RR-103: record the founder decision (eight phrases are outcome 1, stop at once) outside the writer's commits, or have the docs edits reverted.
- RR-106: record the decision "console-only handoff, no extra owner message" for an opted-out owner who asks for a person.
- RR-123: add `app/engine/cards.py` (`optout.confirm*` strings) to a later scope so every opt-out confirmation gives the same restart instruction.
- The PR should state the out-of-list files (`app/seed.py`, `tests/golden/*.json`, `docs/compliance/template-register.md`, `docs/PRD.md`, `docs/KNOWN_ISSUES.md`).
- Not run here: Claude-mode demo_check and llm_smoke (no key in this VM); the local step runs them.
