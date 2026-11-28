GATE FAILED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 5

Tip judged: `edbf6ff` (detached `origin/rr-bug-claims-checks`). Diff: `git diff origin/main...HEAD`.
Claude-mode demo_check and llm_smoke were **not** run here (no Anthropic key in this VM); a separate local step runs them.
The previous-findings list handed to this round was empty, so there were no earlier probes to replay; every new test file
was re-run against the base instead (row 4).

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Files outside the writer's list | One: `tests/eval/test_providers_guards.py` (3 lines, `read_text(encoding="utf-8")`). Justified: CI has a `windows-latest` leg and `app/` on main already holds files cp1252 cannot decode (`app/ai/language.py`, `app/i18n/hi.py`, `app/i18n/mr.py`), so the test fails there without it. It loosens no check. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*`, `tests/test_rr25a_findings.py` (that file is not on main). |
| 2 | Full no-key suite `env -u ANTHROPIC_API_KEY pytest -q` | 6779 passed, 0 failed, 0 skipped (341 s). The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway code | 15/15 passed (0.7 s). Server stopped; nothing listening on 4300 or 4650-4699 afterwards. |
| 4 | New tests vs the base (`git archive` of merge-base + the 9 new test files) | 178 failed, 134 passed on base; all pass on the branch. Every repro group fails on base; the groups that pass on base are the "true sentence still passes" / "still sent back" guards, as expected. |
| 5 | Adversarial probes through `grounding.verify` (the engine path every Claude draft goes through), Rohan's ledger | 70 probes, 59 behaved; 11 did not. After re-checking against base and re-wording, 7 findings below (all also fail on base: gaps left in the tickets' scope, not regressions). |
| 6 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `db43320`), no conflicts. Branch is behind main by the RR-20 / RR-78 merges only. |

Probes that behaved (sample): RR-110 "SBI General comes to ₹12,668.", "will set you back ₹12,668", "SBI General: ₹12,668.",
"The SBI General quote is ₹12,668.", `charges {{get_quotes[SBI General].breakdown.net}}` all blocked; "costs ₹14,948, of which
₹12,668 is before GST" passes. RR-111 en-dash, "gives you cashless repairs", "Even SBI General is…", Hinglish "bhi … cashless
hai", "With SBI General you still get cashless…", "HDFC ERGO is not cashless…", "Every insurer on the card is cashless…" all
blocked; true lists pass. RR-113 "Personally, I'd pick…", "My pick would be…", "If I were you, I'd take…", "Most drivers
choose…", "Lots of owners prefer…", "You ought to renew today.", "Better renew right away.", "lose your No Claim Bonus if you
delay", "SBI General le lijiye.", "Go for the cheapest one.", "Jaldi renew kar lijiye." all blocked; refusals and facts pass.
RR-117 "top on price", "the priciest", "Bajaj Allianz is the cheapest." blocked. RR-120 "Since SBI General is your current
insurer", "Your existing insurer, SBI General,", "You're with SBI General at the moment.", "Your policy is with Bajaj Allianz
right now.", "I can't remove Bajaj Allianz … since it's your current insurer." blocked; true forms and "If you switch, you're
with SBI General from 26 Dec 2026." pass.

## Findings

1. **RR-112 (medium-high): a wrong-way gap between two named insurers passes in the most common wording.**
   "SBI General is ₹560 more expensive than HDFC ERGO." passes (SBI General is ₹560 cheaper). So do "SBI General is ₹560 pricier
   than HDFC ERGO.", "SBI General is ₹560 more costly than HDFC ERGO." and "SBI General is ₹560 steeper than HDFC ERGO."
   The same sentence with "costlier" or "higher" is blocked. (The true "HDFC ERGO is ₹560 pricier than SBI General." passes,
   so these words are not read for direction at all.) The direction word list `_MORE`
   (`app/ai/binding.py:350`) has `costlier|dearer|higher` but not `pricier`, `expensive`, `more costly`. One-insurer forms also
   pass: "SBI General works out ₹560 pricier.", "With SBI General you'd spend ₹560 more.", Hinglish
   "HDFC ERGO mein ₹560 kam lagega." (HDFC ERGO costs ₹560 more). The ticket asks that false directions in common words fail.

2. **RR-111 (high): "SBI General, like HDFC ERGO, is cashless at your dealer's workshop." passes.** Also "SBI General, just
   like HDFC ERGO, …", "SBI General, as well as HDFC ERGO, …" and "Bajaj Allianz, like HDFC ERGO, …" (the last is true, shown
   for contrast). The leading form "Like HDFC ERGO, SBI General is cashless…" is blocked. A parenthetical insurer between the subject
   and "is cashless" takes the claim, so the false claim about the subject is never read. This is the demo's central trade-off
   in a roundabout form.

3. **RR-120 (medium): a false negative or Hinglish claim about the current insurer passes.**
   "HDFC ERGO is not your current insurer.", "HDFC ERGO isn't your current insurer.", "You're not with HDFC ERGO right now."
   (HDFC ERGO is Rohan's current insurer) and "Aapka abhi ka insurer SBI General hai." all pass. "Aapka current insurer SBI
   General hai." is blocked. The ticket: a claim that names the owner's current insurer and does not match the book should fail.

4. **RR-108 (medium): a true trade-off list in the reference form is still sent back when the run word is "instead of".**
   Demo ledger (get_renewal + compare_quotes), asked "why is SBI General cheaper, what do I lose?":
   `Switching to SBI General, you give up:\n- cashless repairs at your dealer's workshop\n- a share of claims paid of
   {{compare_quotes[SBI General].claims_paid}} instead of {{compare_quotes[HDFC ERGO].claims_paid}}` is blocked
   (`misused: ["99.5%"]`). The lead-in names one insurer, so the nameless bullet is given to SBI General, and "instead of" is not
   read as a run ("against", "vs", "versus", "compared with" are). The same bullet after "SBI General is cheaper than HDFC ERGO.
   What you give up:" passes. Twice in a turn this is the RR-108 handoff on the demo's first question.

5. **RR-108 (low): the order rule covers references only.** "SBI General is cheaper than HDFC ERGO. What you give up:\n- Share
   of claims paid: 99.5% against 97.1%." passes while the same run written with references in that order is blocked
   (`misused: ["99.5%", "97.1%"]`). Either reading is defensible for "give up", but the two forms now disagree; handwritten is
   again laxer than the taught reference form.

6. **RR-117 (low): ranking siblings still unread.** "SBI General ranks last on price." and "SBI General comes last on price."
   pass (it is the lowest premium); "New India rejects the fewest claims." passes (New India has the lowest share of claims
   paid on the card, 92.2%). The fixed forms ("comes first on price", "fewest claims rejected") are blocked.

7. **Note, not blocking: out-of-list file** `tests/eval/test_providers_guards.py`, justified above (Windows CI encoding).

All seven are also open on the base (none is a regression). Findings 1-4 are inside the expected outcomes of RR-112, RR-111,
RR-120 and RR-108; 5-6 are low.

## Doc lines for the orchestrator

- RR-108/111/112/113/117/120 gate r5 (cloud): no-key suite 6779 passed, hygiene 35/35, simulated demo_check 15/15, merge
  clean; Claude-mode demo_check and llm_smoke not run in the cloud (no key), run locally.
- Open after r5: "₹560 more expensive / pricier / more costly than" wrong-way gaps; "X, like Y, is cashless…"; "Y is not your
  current insurer" and Hinglish "abhi ka insurer"; "instead of" runs under a one-insurer lead-in; "ranks/comes last on price",
  "rejects the fewest claims".
