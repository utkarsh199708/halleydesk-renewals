GATE PASSED

# Gate report: RR-10 `rr-10-known-issues`, round 5

Change judged: `git diff origin/main...origin/rr-10-known-issues` at `7e2c103`. The new fix commits since round 4 are `8439a9c` (failing tests), `c78aa10` (fix), `f26c7a3` (failing tests) and `ad35e35` (fix), plus the merge of origin/main (`7e2c103`).

There is no Anthropic key in this VM. All runs used `env -u ANTHROPIC_API_KEY`. **The Claude-mode demo_check and llm_smoke were NOT run here.** The orchestrator's separate local key step runs them.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat`) | `app/ai/simulated.py`, `tests/test_rr10_payment_handoff.py`, `tests/test_rr10_simulated_plain.py`, `tests/golden/offscript_trust.json`. All are in the allowed list. The golden edit (from `1e4ef1e`, an earlier round) removes `model_only: [must_mention]` from one case, so simulated mode must now mention "20%" as well. That makes the check stricter, not weaker, and it is an existing pinned test. The diff does not touch `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*` or `scripts/demo_check.py`. The round-5 fix commits change only `app/ai/simulated.py` and `tests/test_rr10_simulated_plain.py`. Nothing was added outside scope. |
| Finding 1, the 7 original probes (HTTP, price card) | **Fixed.** Every probe now gets `claim_not_on_record`, `handled_by=operator`, reason "owner mentions a claim the record does not show", and one `handoff_raised` on the first message. On main the first message was a miss. |
| Finding 1, the regression pair ("A tree fell…" then "My car was vandalised…") | **Fixed.** Main: `operator`, 1 handoff, after two misses. Branch: `operator`, 1 handoff, on the first message. |
| Finding 1 tests against the pre-fix commit `c9d9eb0` | 8 failed, as the commit says. All pass on the branch. |
| New tests against an `origin/main` archive | `test_rr10_simulated_plain.py` + `test_rr10_payment_handoff.py`: 43 failed, 21 passed. The `new_event_on_a_record_that_already_has_a_claim` tests: 12 of 12 fail on main. The passes on main are "as on main" guards and the already-fixed payment item, which is expected. |
| `tests/test_hygiene.py` + both `test_rr10_*` files on the branch | 99 passed |
| Full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **7200 passed, 0 failed** (325.9 s), including ui_smoke |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**. The server was stopped afterwards. |
| Merge-readiness: `git merge-tree --write-tree origin/main HEAD` | Exit 0, no conflicts |
| Claude-mode demo_check, llm_smoke | Not run here (no key). Left to the local key step. |

## Adversarial probes (real HTTP path, price card, branch compared with main)

- **Claims question + event outside `CLAIM_EVENT`** ("how do I claim, my car was keyed", "How do I make a claim? My car was hit", "my side mirror came off, how do I claim", "a truck reversed into my car, how do I claim", "rat bit the wires…", "water logging…", "puncture", "in the garage after yesterday"): all of them are a miss on the branch, as on main. A second miss hands over, as on main (pair checked). `CLAIM_HOW_ONLY` is anchored to the whole message, so these never get the how-to reply. This is the robust fix the round-4 finding asked for.
- **Claims question + other event words** ("a stone hit the glass", "hailstorm damage"): immediate handoff.
- **Bare claims questions** ("how do i make a claim", "How do I make a claim? " with a trailing space, "how can we file an insurance claim?", "What's the claim procedure?", "Is there a helpline number for claims?"): `a_person_can_answer`, understood, nobody brought in. "How do I make a claim??" stays a miss, which is the safe direction.
- **Records with a claim on record** (`claims_in_term=1`, at quotes_shown, insurer_chosen and payment_pending): the new tests cover this. They hand over with the standard person line, and nothing in the reply reads as confirming the new event.

## Findings

None blocking or should-fix.

Observations (no action needed for this gate):

1. **observation: an event in words outside `CLAIM_EVENT` combined with a non-claims plain question is answered.** The code comment says "an event with no claims question: as before this branch, a miss", but these examples get an answer:
   - "Someone keyed my car, is zero dep covered?" gets the zero-dep note.
   - "my car was hit, is zero dep covered?" also gets the note. `CLAIM_EVENT` has `got hit` but not `was hit`.
   - "someone reversed into my car, what is my premium?" gets the prices.
   - "I reversed into a pole, is engine protect included?" gets the note.

   Each is understood with no handoff. On main, two such messages in a row handed over through the miss counter. Not raised as a finding, for two reasons:
   - Main already answers questions it understands without checking for event words. For example, "gaadi thok di kisi ne, premium kya hai?" gets the prices on main and on the branch alike. The new rules follow the same treatment.
   - Main's detection for FR-24 ("a claim the owner mentions") is the `CLAIM_PAST` word list, which does not catch these phrasings on main either.

   If wanted later, a one-line follow-up adds `was\s+(hit|bumped|keyed)`, `keyed` and `reversed\s+into` to `CLAIM_EVENT`.
2. **observation: over-escalation, which is the safe direction.** "How do I claim if I have an accident later?" and "no damage, just asking how do I claim" hand over at once. The cause is the `accident` and `damag` words in `CLAIM_EVENT`, which ignore tense and negation. Main gave a miss. This is harmless for the owner, though it adds load for operators.

## Doc lines for the orchestrator (docs/KNOWN_ISSUES.md, not edited here)

- Item 12 (simulated "didn't follow" on plain questions): mark it closed by RR-10. Plain questions about the premium, the policy end date, when the policy comes, yes/no questions about known add-ons, and bare claims how-to questions are now answered in simulated mode. A claims question that reports an event in known words hands over at once (FR-24). A claims question with anything else in it stays a miss, so the second one hands over as before.
- New "Behaviour to know about" line (optional): in simulated mode, a plain question that also reports damage in words outside the event list (for example "my car was keyed", "was hit", "reversed into") is answered without bringing in a person. A person still comes in if the owner asks for one or after two misses in a row.
