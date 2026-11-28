GATE FAILED

# Cloud gate: RR-26 compliance pack (`rr-26-compliance-pack`), round 1

Checked commit `27d03ca` (origin/rr-26-compliance-pack), base origin/main `acd0163` (merge-base `b9be754`).
No-key run only. **Claude-mode demo_check and llm_smoke were NOT run here** (no Anthropic key in this VM); a separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Diff scope (`git diff origin/main...HEAD --stat`) | PASS. 9 files, all allowed: 7 new files under `docs/compliance/`, new `scripts/compliance_pack.py`, new `tests/test_rr26_compliance_pack.py`. No edit to product code, `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `docs/PRD.md`, `scripts/*smoke*`, `scripts/demo_check.py`. |
| 2a | Full no-key pytest | PASS. `4045 passed in 158.17s`, exit 0. No ui_smoke failure, nothing skipped. |
| 2b | `tests/test_hygiene.py` alone | PASS. `35 passed` |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway access code | PASS. `All 15 steps passed`. Server stopped afterwards (healthz no longer answers). |
| 4a | New tests on base code (`git archive origin/main` and the merge-base, plus the branch test file) | PASS. 1 failed + 7 errors, 1 passed. The one that passes is `test_pack_has_no_price_or_commercial_terms`, which passes trivially because the directory is empty. |
| 4b | Branch pack and script on current origin/main code (main has moved since the branch point) | PASS. 9 passed, so the generated files are still in sync after merge. |
| 4c | Adversarial drift inputs (scratch copies) | Mixed. See below. |
| 4d | Live HTTP path: reset, remind all 60 renewals, compare every sent reminder line with the register | PASS for what the seed sends (15 reminders: renewal_first, renewal_followup, renewal_last_week, renewal_lapsed). Every line matches a register line, allowing for names, dates and day counts. |
| 4e | Engine path: conditional wording branches | FAIL. See finding 1. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (`79f413a…`), no conflicting files. |

Adversarial inputs (the branch test file was run on a scratch copy each time):

| Input | Caught? |
|---|---|
| Template sentence changed in `templates.py` | yes (2 fail) |
| Button title changed | yes (2 fail) |
| `person_followup` category flipped to marketing | yes (2 fail) |
| New template added to `TEMPLATE_NAMES`/`TEMPLATE_META` | yes (5 fail, KeyError in hand-kept dicts) |
| Hinglish string changed in `cards_more.py` | yes (2 fail) |
| Insurer panel shrunk (changes "from 10 insurers") | yes (2 fail) |
| `STOP_LINE` changed | yes (3 fail) |
| Hand edit of `template-register.md` / `hinglish-wording.md` | yes (2 fail each) |
| "This flow is compliant with IRDAI." added to a pack file | yes (1 fail) |
| "The reminders are IRDAI compliant." added | **no** (9 pass) |
| "Templates approved for production." added | **no** (9 pass) |
| A made-up Halley Desk fee line added ("Rs 4,999 per month per dealer") | **no** (9 pass) |
| `RENEWALS_PARTNER_NAME` / `RENEWALS_NCB_GRACE_DAYS` / `RENEWALS_REMINDER_STYLE` set while running pytest | test passes (conftest clears `RENEWALS_*`); `scripts/compliance_pack.py --check` with `RENEWALS_PARTNER_NAME` set reports out of date (exit 1) |

A grep of `docs/compliance/` and the script finds no "compliant", "approved" or "approval", and no Halley Desk price or fee. Sample data is the existing synthetic demo data: Rohan Mehta, Demo Motors, `DEMO-` numbers, example.com.

## Findings

1. **The register leaves out wording the code sends to owners (blocking).** The task asks for the owner-facing wording, generated from the code. The generator renders one case per template, so some sentences that really go out never reach the reviewer. I checked these on the engine path with the generator's own synthetic row:
   - `renewal_last_week` says "Sent when: Steps 3 and 4, 7 days and 1 day before", but only the 7-day text is shown. Step 4 sends "…ends tomorrow at midnight, on 25 Dec 2026." (`_ends_phrase`, `app/channel/templates.py:181`). That sentence is not in the register. The 0-day branch "…ends today at midnight, on …" is missing too. This urgency wording is what open item 4 asks Meta-category questions about.
   - `policy_issued` with a document adds "The policy document is attached." (`templates.py:351`). The demo flow always attaches the PDF (demo_check step 13), so the policy message owners actually get differs from the register.
   - The `renewal_lapsed` marketing variant has two more forms that are not shown: "If you renew within N days of the end date, your N% No Claim Bonus is kept." and "If you renew today, …" (`templates.py:250-254`).

   Fix: render each branch (days_left 7/1/0; policy with and without document; lapsed marketing with and without `days_left_for_bonus`), and add a test that fails when a branch is missing. File: `scripts/compliance_pack.py` (`_PARAMS`, `build_register`).
2. **One rule in the wording-rules doc misstates where it is enforced.** `docs/compliance/assistant-wording-rules.md` row 3 says the banned-word rule is only a model instruction and "whether any code check backs it is not confirmed here". There is a code check: `app/ai/render.py:26` (`BANNED_WORDS`) and the wording check in `app/ai/grounding.py:34-35`, under PRD FR-19, which the row does not cite. The table's stated purpose is "Each row names where it is enforced", so this row is wrong.
3. **The variable lists are typed by hand, not generated, and one is inaccurate.** `VARIABLES` in `scripts/compliance_pack.py` is a hand-kept dict, and no test ties it to the code. If a template gains a variable, the wording diff fails the test, the writer regenerates, and the variable list stays stale. Today:
   - `renewal_lapsed` lists "No Claim Bonus percent (from the record)", but the default wording never prints the percent; it only decides whether the NCB line appears.
   - The marketing variants use the insurer-panel count and `days_left_for_bonus`, which are not listed.
4. **The sample lapsed figures contradict the engine.** The generator passes `days_left_for_bonus=60` for step 5. The engine computes `grace - days_since_expiry` (`app/engine/reminders.py:144`), which is 87 at 3 days after expiry with the default 90-day grace. So the register shows "in the next 60 days" in the marketing variant, while the default text right above it says "within 90 days". A compliance reader will take that as an inconsistency in the product. Use 87, or derive it from `get_settings().ncb_grace_days - 3`.
5. **The test guard is narrower than the writer's rule** (non-blocking; the docs are clean today). The rule was "never write 'compliant' or 'approved'" and "no prices, fees or commercial terms". `FORBIDDEN` only matches phrases like "is compliant" or "approved by", so "IRDAI compliant" and "approved for production" pass. The price check only lists five phrases, so a made-up fee line passes. Suggest matching the bare words `\bcompliant\b|\bapproved\b`, plus a rupee or fee pattern.
6. **The generator depends on the shell it runs in** (nit). `scripts/compliance_pack.py` reads `RENEWALS_PARTNER_NAME`, `RENEWALS_NCB_GRACE_DAYS` and so on from the operator's environment. Run from a pilot shell, it writes the real partner name into committed docs. The test would catch it in CI, but the leak is already in the working tree. The intro sentence also hardcodes "partner Demo Motors Insurance Broking" instead of using the setting. Fix: clear `RENEWALS_*` inside the script, as `tests/conftest.py` does.
7. **No open item covers `person_followup`'s category** (nit). Open item 4 asks only about the renewal reminders. The question for `person_followup` is whether a generic "a member of the team has an update" sent after the 24-hour window will be classed UTILITY. It has no open item.

## Doc lines for the orchestrator

- Gate note: RR-26 r1 ran no-key only. Claude-mode `demo_check` and `llm_smoke` still need the local step.
- After the fix: `docs/compliance/README.md` should say that the register shows every wording branch (1-day, 0-day, document attached, lapsed variants), and that `python scripts/compliance_pack.py --check` must be run with no `RENEWALS_*` variables set.
