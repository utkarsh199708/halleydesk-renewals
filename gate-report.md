GATE PASSED

# Gate report: RR-86 sales pack (`rr-86-sales-pack`), round 2

Checked at commit `9c4eaff` (detached `origin/rr-86-sales-pack`). The diff is `origin/main...HEAD`. This gate ran in a cloud VM with no Anthropic key. Claude-mode demo_check and llm_smoke were **not run here**; a separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Scope (`git diff origin/main...HEAD --stat`) | 6 files, all NEW under `docs/sales/` (proposal, commercial-model, deck-outline, why-not-binary-semantics, vp-reply-skeleton, open-questions). Nothing outside the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or product code. The fix commits (`ef056b3`, `9c4eaff`) touch only `docs/sales/*`. |
| Finding 1 (unmarked competitor claims) | Fixed. `grep -i "established\|policy-administration"` finds nothing. The spoken paragraph (line 6) is about our product only, and line 8 says so. Every claim about the other company is in C1–C4, each marked "verify before use". |
| Finding 2 (`app/billing` cited) | Fixed. No `app/billing` or `rr-84` anywhere in `docs/sales/`. Line 25 now reads "Usage metering for billing is planned, not merged yet". `app/billing` is still absent on origin/main, so this wording is accurate. |
| Finding 3 (messaging described three ways) | Fixed. The three places now agree with PRD section 15 ("their bill from Meta", PRD line 1025): proposal line 46, slide 9, and commercial-model line 22. The pass-through row (line 15) is basis and value TBD (founder). "at cost" is gone. Open question 3 asks the founder to confirm this and whether any pass-through applies. |
| Finding 4 (hosting stated as included) | Fixed. Line 17 reads "included or separate: TBD (founder)", value TBD (founder). |
| Finding 5 (`{{PILOT_FEE}}` called an env var) | Fixed. Line 28 calls them "template tokens, not variables of any environment" and names `SALES_PILOT_FEE` as an example that is set nowhere. |
| 2. Hygiene `tests/test_hygiene.py` | 35 passed |
| 2. Doc-scanning tests (`test_labels`, `test_security_pack_docs`, `test_foundation`) | 200 passed |
| 2. Full no-key suite | Not run. In round 2 the brief asks for it only if the fix touched files outside the original list. It did not. |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | All 15/15 steps passed in 0.2 s; Assistant: Simulated. The server was stopped and port 4651 checked free. |
| 4. New tests | None. This is a docs-only change and no test was required. Instead I probed the doc rules adversarially (next row). |
| 4. Adversarial probes on the doc rules | **Prices:** no ₹/Rs/INR/lakh/crore/$/% and no 3+ digit figure. The only number is "1,000 reminders", copied from PRD section 15, and it is not commercial. **Contact details and links:** no phone numbers, emails, URLs, images or logos. **Names:** no real insurer or customer names; only the synthetic Rohan Mehta, Ananya Deshpande and "Demo Motors Insurance Broking". **Secrets:** no key-like strings. **Deck:** exactly 10 slides, each with Title, Speaker line, Bullets and Source. Every source file exists on origin/main. **Citations:** spot-checked PRD 2, 7.4, 15 and 17, open questions 1 and 9, and KNOWN_ISSUES items 4 and 13. All match. **VP reply:** seven "TBD from the founder's email" headings, and the file says the email and source report are not in the repo. |
| 5. Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean: tree `0eeed06`, exit 0, no conflicts. |

## Findings

None.

## Doc lines for the orchestrator

- RR-86 sales pack: every commercial figure is a `{{TOKEN}}` or TBD (founder). The founder must fill the tokens outside git, paste the VP's seven headings into `docs/sales/vp-reply-skeleton.md`, and check claims C1–C4 in `docs/sales/why-not-binary-semantics.md` against dated public sources before using them.
- Claude-mode demo_check and llm_smoke still need to be run in the local key-holding step.
