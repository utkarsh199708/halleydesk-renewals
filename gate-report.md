GATE FAILED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 1

- Branch tip judged: `5b6d761` (8 commits, one per ticket), base `origin/main` `0fc5910`, merge-base `1edc452`.
- Diff: `git diff origin/main...HEAD` (11 files, +1187 / -36).
- Run here: no-key suites only (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check and llm_smoke were NOT run here**: no Anthropic key exists in this VM, so a separate local step has to run them.
- Servers: one simulated server on 127.0.0.1:4651, temp `RENEWALS_DB_PATH` under `/tmp/gate-rr108-*`, throwaway access code. It was stopped (health check refused afterwards). Nothing was started on port 4300, and 4300 had no listener.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`--stat`) | PASS. Changed: `app/ai/binding.py`, `app/ai/claims.py`, `app/ai/grounding.py`, and 8 new `tests/test_rr_claims_bugs_rr{108,109,110,111,112,113,117,120}.py`. All are on the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*`, `scripts/demo_check.py` or `.claude/**`. `app/ai/figures.py` is untouched. `tests/test_rr25a_findings.py` does not exist on main, so it could not be updated. |
| 2a | Full no-key pytest | PASS. 4116 collected, 4116 passed, 0 failed, 0 skipped, exit 0. This includes the real-Chrome ui_smoke tests, which rendered and passed in this VM. |
| 2b | `tests/test_hygiene.py` alone | PASS, 35 passed. |
| 3 | Simulated demo_check (port 4651) | PASS, 15/15 ("All 15 steps passed in 0.3 s"). |
| 4a | New tests against an `origin/main` copy (`git archive`) | PASS. 100 of 190 parametrised cases fail on base and all 190 pass on the branch. The 90 that pass on base are the "still passes" and "still sent back" guard cases, plus 2 false sentences base already caught. Every ticket has at least one repro case that fails on base. |
| 4b | Adversarial inputs through `grounding.verify` (the engine path the agent uses), branch vs base | FAIL. About 60 extra inputs, at least 3 per new rule. The new rules catch the false forms well: RR-110 6/6, RR-112 6/6, RR-117 4/4, RR-120 3/3, RR-111 5/6, RR-113 6/6. But one change **loosens an existing check** (finding 1) and several new rules **block true sentences that pass on base** (findings 2 to 4). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean, tree `11754b6`, no conflicting files. |
| 6 | Claude-mode demo_check, llm_smoke | NOT RUN here (no key). Needs the local step. |

## Findings

1. **High: RR-108 loosens an existing check (the writer was told "never loosening any check").** `_in_spoken_order` (`app/ai/binding.py`, used from `_owner`) seeds `reply.spoken` from the owner's message (`reply.spoken = list(reply.context)` in `check`). As a result, a nameless run of figures is accepted when it follows the order of an insurer that only the owner named, even when the reply itself was speaking of a different insurer. The repro uses the demo ledger (get_renewal + compare_quotes) with `asked="why is SBI General cheaper, what do I lose?"`:
   - `Bajaj Allianz is the other cashless option. Share of claims paid: {{compare_quotes[SBI General].claims_paid}} against {{compare_quotes[Bajaj Allianz].claims_paid}}.` Base: sent back ("97.1% is the figure the tools returned for SBI General ... the reply was speaking of Bajaj Allianz"). Branch: passes. The reader sees only Bajaj Allianz named and reads 97.1% as Bajaj Allianz's.
   - The same happens with the run as a bullet under `Bajaj Allianz is cashless at your dealer's workshop.`: blocked on base, passes on the branch.
   - Without `asked`, the branch still blocks it, which confirms that the owner's message is what lets it through.

   Fix direction: count only insurers the reply itself has named for the spoken order. Alternatively, require every insurer of the run to be named in the reply before that sentence. The RR-108 demo draft names both SBI General and HDFC ERGO in the reply, so it would still pass.

2. **High: RR-113 `_FIRST_PERSON_PICK` blocks the assistant's own refusals and other non-advice sentences.** All of these pass on base and are sent back on the branch, each with the note "picks for the owner":
   - `I'd prefer to leave the choice to you.`
   - `I'd stay neutral on which one to take.`
   - `I'll stick to the facts on the card.`
   - `I'd keep this chat open in case you have more questions.`
   - `I'll pick up from here if you have more questions.`
   - `I would switch the language to Hindi if you prefer.`
   - `I'd wait for your reply before sending the link.`

   These problems land in `misused`, so the reply is not grounded. Two such drafts lead to the simulated reply plus a handoff. That is the failure RR-108 set out to remove, and here it happens on exactly the advice-bait turns where the model refuses correctly ("I'd prefer to leave the choice to you" is the natural refusal). Fix direction: only fire when the verb takes an insurer or option as its object (an insurer name, "the cheapest", "this one", "it"). Do not fire on "I'd prefer to ...", "I'd stay neutral", "I'll stick to the facts", "I'll pick up", or "switch the language".

3. **Medium: RR-113 `_SOCIAL` blocks true general facts that make no pick.** Both pass on base and are blocked on the branch ("presses the owner with what others choose"):
   - `Many owners switch insurers at renewal; your No Claim Bonus moves with you.` (a true answer to "will I lose my bonus if I switch?")
   - `Other owners renew with the same insurer or switch: both keep the bonus.`

   Fix direction: require the social-proof verb to take a named insurer or option ("Most owners pick SBI General"), not a general verb like "switch" or "renew".

4. **Low: RR-120 blocks a true sentence where the pronoun comes before its name.** The repro uses Vikram's case (current insurer Bajaj Allianz): `HDFC ERGO costs more. Since it's your current insurer, Bajaj Allianz stays on the card.` The branch sends it back ("current insurer on the record is Bajaj Allianz, not HDFC ERGO"); base passes it. When no name stands before the pronoun, `_current_insurer` falls back to the previous sentence's single insurer, even though the clause's own subject comes right after. Fix direction: when no name precedes the pronoun in the sentence, use the first name after the clause before falling back to the context.

5. **Low (a gap the ticket left open, not a regression): RR-111 list form with a bracketed price before the colon.** `SBI General (₹14,948): cashless at your dealer's workshop.` is false and passes on both base and branch. `_LIST_GAP` (`\s*(?:[:(–—]|-(?=\s))[^:();]{0,90}`) excludes `)` and `:`, so the gap "(₹14,948): " does not match. It is a close sibling of the forms listed in the ticket, `- SBI General: ₹14,948, cashless ...` and `- SBI General (cashless ...)`, both of which are now caught.

Checked and found correct (no finding):
- **RR-110:** these are sent back: "comes to", "SBI General: ₹12,668.", "charges ₹12,668 all-in", "will set you back", the Hinglish premium form, and `.breakdown.net` "with GST". These pass: "₹14,948, or ₹12,668 before GST", "the net is ₹12,668", "Of SBI General's ₹14,948, own damage is ₹9,849".
- **RR-112:** these are sent back: wrong one-side gaps ("₹560 more with Bajaj Allianz", the Hinglish "zyada lagega" form), the wrong pair in "differ by", from-to in the wrong direction or the wrong order, and an insured value stated as a cost. The true versions pass.
- **RR-117:** these are sent back: "number one for claims paid", "top on price", "fewest claims rejected", "third cheapest". These pass: a true "second cheapest", "number one on price", "the highest it has been", and "HDFC ERGO's premium is the highest".
- **RR-120:** these are sent back: "it's your present insurer", "you're with HDFC ERGO right now", "as it remains your current insurer". These pass: "it becomes your insurer" and "..., which is your current insurer" said of the right name.
- **RR-109:** this change only adds the field hint to the retry note. Its tests pass.

## Doc lines for the orchestrator (not written by this gate)

- KNOWN_ISSUES candidate, if the branch merges before findings 1 to 3 are fixed: "Claims check (RR-113): first-person sentences such as 'I'd prefer to leave the choice to you' or 'I'll stick to the facts' are sent back as advice; two in a row hand off. Social-proof rule sends back 'Many owners switch insurers at renewal'."
- KNOWN_ISSUES candidate: "Claims check (RR-108): a nameless run of figures may be read in the order the owner's message named insurers, even when the reply speaks of a different insurer."
- Gate note: Claude-mode demo_check and llm_smoke for rr-bug-claims-checks still need the local keyed run.
