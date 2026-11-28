GATE PASSED

# RR-10 gate, round 4: `rr-10-known-issues` at a90582d (base origin/main 7ccfaa9)

Claude-mode demo_check and llm_smoke were NOT run here: there is no Anthropic key in this VM. Every suite ran with `env -u ANTHROPIC_API_KEY`. The orchestrator's separate local step runs those two.

## Results

| Step | Result |
|---|---|
| Previous findings | The PREVIOUS FINDINGS list in the gate prompt was empty, so there was no numbered finding to reproduce. Instead I re-ran the probes for the gate round 1 and round 2 findings that are pinned in `tests/test_rr10_simulated_plain.py` (questions about what a cover is valid for, NCB questions, end date first). All of them pass. |
| 1. Diff stat | 5 files: `app/ai/simulated.py` (+50), `tests/test_rr10_simulated_plain.py` (new, 212), `tests/test_rr10_payment_handoff.py` (new, 52), `tests/golden/offscript_trust.json` (-3), `tests/eval/test_providers_guards.py` (3 lines). None of `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*` or `scripts/demo_check.py` is touched. Two files are outside the list; both are justified (observations 1 and 2). |
| 2. Full no-key pytest | `6891 passed in 310.57s`, exit 0. Nothing failed and nothing was skipped, ui_smoke included. |
| 2b. `tests/test_hygiene.py` on its own | Passed (run together with the rr10 and provider-guard files: 82 passed). |
| 2c. Provider guards under a non-UTF-8 locale | `LC_ALL=C PYTHONCOERCECLOCALE=0 PYTHONUTF8=0 ... tests/eval/test_providers_guards.py`: 13 passed. |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | 15/15 steps passed in 0.6 s. The server was stopped and its temp DB removed. |
| 4a. New tests against a `git archive origin/main` copy | `test_rr10_simulated_plain.py` + `test_rr10_payment_handoff.py`: **23 failed, 11 passed**. Every fix test fails on base. The 11 that pass are regression guards that should also pass on base: the payment-handoff regression (item already fixed on main), questions that are not about the policy end, unclear text that still hands over, and out-of-scope questions. |
| 4b. The same tests on the branch | All pass. |
| 4c. Adversarial probes, real HTTP path (`/api/sim/conversations/{id}/inbound`), branch compared with base | 30 inputs across the quotes_shown, insurer_chosen, payment_pending and issued states, a held chat, and a miss / plain / miss sequence. No state change, no payment created, no handoff raised, and no figure-check fallback. Unclear text still misses. A miss, then a plain question, then a miss does not hand over, because the plain answer breaks the run. With a person holding the chat the assistant stays silent. In payment_pending, "What is my premium?" gets the existing closed-card reply plus the engine's open-link card. The state stays payment_pending and the payment count stays at 1. A 2001-character message is refused with 422 by the existing input cap. Every changed reply on the branch was "Sorry, I didn't follow that" on base. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree 7de7cf5), no conflicts. |

## Findings

None blocking or should-fix.

Observations (no action needed for this gate):
1. `tests/eval/test_providers_guards.py` is outside the list. The change only adds `encoding="utf-8"` to three `read_text()` calls (Windows CI fix): the checks and files are the same, and it passes under the C locale. The same latent bug is on main.
2. `tests/golden/offscript_trust.json` is outside the list. It drops the `model_only: [must_mention]` waiver on "kya mera NCB chala gaya?", so the simulated reply must now say "20%" too. This tightens a check and does not weaken one.
3. "Is my policy still active?" gets the end date, then the general lapse sentence ("A lapsed policy has ended without renewal, so the car is not insured"). The policy here is in force, so a reader could misread that sentence. The reply opens with the end date, and the tests pin it as designed.
4. "when does the policy end for my other car?" gets this car's end date.
5. Some yes/no term questions get the plain term note, which doesn't really answer them. "Do you sell zero dep for bikes?" gets the zero-dep note.
6. After a policy is issued (SBI General), a term question still quotes the add-on price "in your quote from HDFC ERGO". This is the wording `render.term` already uses, not new code. The change only makes it reachable from a yes/no phrasing.
7. Hinglish plain questions ("kab tak meri policy chalegi?") are still a miss. That is unchanged from base and not a regression.

## Doc lines for the orchestrator (docs/KNOWN_ISSUES.md)

- Item 12 (simulated "didn't follow" on plain questions): mark fixed by RR-10. The premium, the policy end, a yes/no question about a known term, how to claim (a person can answer, nobody brought in), and when the policy comes now get existing replies. Unclear text is still a miss, and a second miss still hands over. Hinglish plain questions are still a miss.
- Item 23 (signed payment while a person holds the chat): already fixed (rr-24-payment-handoff). It now also has an HTTP regression test for Talk to a person with the pay link open (`tests/test_rr10_payment_handoff.py`).
- The other four items are as the writer reported (already fixed on main). Item 20, the restart from an expired pay link, stays with a person by recorded decision.
