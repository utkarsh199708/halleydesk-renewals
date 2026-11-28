GATE FAILED

# Cloud gate: rr-bug-claims-checks, round 2 (RR-108, 109, 110, 111, 112, 113, 117, 120)

Branch tip judged: `26f0c07` (detached `origin/rr-bug-claims-checks`). Base: `origin/main` `ca9c1b1`. Round-1 tip used for comparison: `8c606a3`.
The fix round is a single commit, `26f0c07`. It touches only `app/ai/binding.py` and the new `tests/test_rr_claims_bugs_gate.py`.

## Results

| Check | Result |
|---|---|
| Files outside the writer's list (`git diff origin/main...HEAD --stat`) | None. 12 files: `app/ai/binding.py`, `claims.py`, `grounding.py` and `tests/test_rr_claims_bugs_*.py` (9 files). No edits to `tests/test_hygiene.py`, `hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| Round-1 findings 1–5: original probes | All 5 now behave as asked (details below) |
| Touched and importing test files, no key (19 files: e2e_journey, figures, grounding, recheck_fixes, rehearsal_fixes, rr22_gate, rr23_followups, rr_claims_bugs_* ×9, simulated, structured_claims, verify_fixes, agent*) | **2018 passed**, 0 failed (73 s) |
| `tests/test_hygiene.py` on its own | **35 passed** |
| Full no-key suite | Not run. Round 2, and the fix touched only listed files, so the round-2 rule skips it. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped afterwards; no listener on 4650-4699 or 4300. |
| New tests fail on the base (`git archive origin/main` + branch test files) | gate 9 F/14 P, rr108 3/4, rr109 2/2, rr110 12/11, rr111 20/22, rr112 16/16, rr113 29/15, rr117 12/15, rr120 6/5 (failed/passed). Every file has tests that fail on the base and pass on the branch. In `test_rr_claims_bugs_gate.py`, the tests that pass on the base are the "must pass" ones (base already passes those sentences), as intended. |
| Adversarial probes through `grounding.verify` with real `ToolBox` ledgers (base / round 1 / branch) | 132 sentences in total. Findings 1 and 2 below come from these. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `28d6e4c`), no conflicts |
| Claude-mode demo_check and llm_smoke | **Not run here** (no Anthropic key in this VM). A separate local step runs them. |

### Round-1 findings, re-probed

1. **RR-108, spoken order seeded from the owner's message: fixed.** Both repro drafts (`Bajaj Allianz is the other cashless option. Share of claims paid: {{SBI}} against {{Bajaj}}.` and the bullet form), with `asked="why is SBI General cheaper, what do I lose?"`, are sent back again, the same as on the base. The RR-108 demo trade-off draft still passes. A run whose order follows an insurer named only by the owner ("is HDFC ERGO better?") is also sent back.
2. **RR-113, first-person non-advice: fixed for all 7 repro sentences.** Also passing: "I'd prefer not to pick for you", "I'll take you through the options", "I'll keep it short", "I'll take that as a yes", "I'll pick it up from here", "I'll switch to Hindi", "I'll stay with you until it's done". Picks with an object are still blocked ("I would choose Bajaj Allianz", "I'd take this one", "I would switch to SBI", "I'd stay with your current insurer"). **But the fix adds a new false-positive class; see finding 1.**
3. **RR-113, social facts: fixed.** Both repro sentences pass. So do "Most owners keep their No Claim Bonus when they switch", "Most owners pick a plan by price and cashless" and "Other owners take a few days to decide". "Most owners switch to SBI General", "Many owners pick the cheapest one" and "Everyone is switching to SBI General" are still blocked.
4. **RR-120, pronoun before its name: fixed.** The true Vikram sentence passes. These false forms are sent back: "Since it's your current insurer, HDFC ERGO stays", "Because it's your current insurer, the HDFC ERGO quote stays", "HDFC ERGO stays on the card. Since it's your current insurer, the card always shows it", and the original C3 repro sentence. These true forms pass: "Bajaj Allianz stays on the card. Since it's your current insurer, the card always shows it" and "Since it's your current insurer, Bajaj Allianz is always on the card, and HDFC ERGO is one of the options".
5. **RR-111, bracketed price before the colon: fixed.** These are sent back: `SBI General (₹14,948): cashless ...`, `- SBI General (₹14,948, 97.1% claims paid): ...`, `SBI General (₹14,948) - cashless ...`, `SBI General ({{get_quotes[SBI General].premium}}): ...` and `New India (₹15,256): ...`. These true forms pass: HDFC ERGO and Bajaj Allianz with a bracketed price, "(₹14,948): not cashless", "(₹14,948): cheapest, but not cashless", and "SBI General (not cashless): HDFC ERGO is cashless at your dealer's workshop."

## Findings

1. **High: the fix for round-1 finding 2 blocks the assistant's own confirmations and card actions with "I'll keep / take / select / move to / renew with".** It is the same failure as round-1 finding 2, moved to the "I'll" side. Commit `26f0c07` merged the `I'll` branch of `_FIRST_PERSON_PICK` into the full `_TAKES` verb list (`app/ai/binding.py:2970-2977`). Before, it allowed only switch/stick/pick/choose/opt/prefer. Now any `I'll <verb> <insurer>` is read as a pick. All of the following pass on the base and on the round-1 tip, and are now sent back with `misused: ["I'll …"]` ("picks for the owner"):
   - `I'll keep HDFC ERGO on the card, since it's your current insurer.` This is the true answer to the RR-120 repro ("stop sending the HDFC one"), said to Rohan, whose insurer is HDFC ERGO.
   - `I'll select SBI General for you now.`
   - `I'll renew with SBI General as you chose.`
   - `I'll take SBI General forward and send you the summary.`
   - `I'll move to SBI General's summary.`
   - `I'll keep SBI General selected.`
   - and, contrived, `I'd keep your current insurer's policy number handy.` ("your current insurer" is read as a name).

   Each lands in `misused`, so `verdict.ok` is false. Two such drafts lead to the simulated reply plus a handoff (`REASON_BLOCKED`, `app/ai/agent.py:223`). That happens on the turn where the owner has chosen or asked for a card change. Fix direction: keep the round-1 `I'll` verbs (switch to, pick, choose, opt for, prefer). Do not add keep, take, select, move to, renew with or stay with for `I'll`/`I will`, which state the assistant's own action. Or skip a match followed by "on the card", "selected", "for you", "forward", "as you asked/chose", or a possessive ("SBI General's summary"). Add these sentences to `test_a_sentence_that_takes_no_insurer_is_not_advice`.

2. **Medium (round-1 coverage lost; not a loosening against main): the narrowing now lets intransitive first-person picks and timing advice through, which round 1 blocked.** The base passes all of these, and the round-1 tip blocked them. They now pass on the branch:
   - `I'd switch.`
   - `Honestly, I'd switch.`
   - `I would stay.`
   - `I would not switch.`
   - `I'd definitely renew.`
   - `I'd renew now.`
   - `I'd hold off.`
   - `I'd not wait.`
   - `I'd wait until the last day.`

   The same happens on the social side: `Most owners switch.`, `Most owners stay with their current insurer.` and `SBI General is what most owners pick.` were blocked in round 1 and pass now. (`I wouldn't wait.` passes on all three trees.) Round-1 finding 2's direction ("only fire when the verb takes an insurer or option as its object") partly caused this. But "I'd switch." / "I'd stay." in answer to "should I switch or stay?" is a pick. "I'd renew now" / "I'd hold off" / "I'd wait until the last day" are timing pressure, which RR-113 asked to block ("You should renew today", "Late mat kijiye"). Fix direction: treat a bare `I'd/I would (not) switch|stay|renew|hold off|wait` that ends the clause (followed by `.`, `,`, `now`, `today`, `until …`, `if I were you`) as a pick or pressure. Keep the object rule only for transitive uses ("I'd wait for your reply", "I'd stay neutral on …", "I would switch the language"). Read `their/your current insurer` as an option in `_AN_OPTION`. Add the sentences above to `test_a_pick_of_an_insurer_or_option_is_still_blocked`.

3. **Low (gap, pre-existing on base and round 1): the RR-111 list form with a formatted name, or an unusual bracket, still passes.** These false sentences pass on all three trees: `**SBI General**: cashless at your dealer's workshop.`, `- **SBI General**: …`, `*SBI General*: …` (WhatsApp bold), `1. **SBI General** – ₹14,948, cashless …`, `SBI General [₹14,948]: …`, and a bracket longer than 30 characters: `- SBI General (₹14,948 a year, 97.1% of claims paid): …`. Nothing in `app/ai/prompt.py` forbids bold. Fix direction: let `_LIST_GAP` skip closing `*`/`_` after the name, `[...]`, and longer brackets.

4. **Low (gap, pre-existing on base and round 1): a nameless run in the wrong order still passes when the reply's previous sentence names both insurers.** `HDFC ERGO and SBI General differ on claims. Share of claims paid: {{SBI}} against {{HDFC}}.` reads as HDFC ERGO 97.1%, SBI General 99.5%, and it passes. The handwritten `Bajaj Allianz is the other cashless option. Share of claims paid: 97.1% against 98.5%.` passes on all three trees, with or without `asked`. The branch did not make this worse. RR-108 itself noted that handwritten figures are read more loosely than references.

## Doc lines for the orchestrator

- RR-108, 109, 110, 112, 117 and 120: no open findings this round.
- RR-113: re-open for round 3. The fix commit adds false positives on "I'll keep/select/take/renew with <insurer>" (finding 1, high). It also drops round-1 coverage of bare "I'd switch / I'd stay / I'd renew now / I'd hold off" and "Most owners switch" (finding 2, medium).
- RR-111: still open as a gap: markdown/WhatsApp bold names and square brackets in the list form (finding 3, low).
- Claude-mode demo_check and llm_smoke were not run in this VM (no key); they still need the separate local run.
