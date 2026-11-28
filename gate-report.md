GATE FAILED

# Gate report: RR-26 compliance pack (`rr-26-compliance-pack`), round 2

Head judged: `f1cccb2` (fix commit) on top of `6341f68` (merge of main) and `27d03ca`. Diff: `git diff origin/main...HEAD`.
Claude-mode demo_check and llm_smoke were **not** run here (this VM has no Anthropic key); a separate local step runs them.

## Results

| Check | Result |
|---|---|
| Files outside scope (`--stat`) | None. 9 files: `docs/compliance/*` (7), `scripts/compliance_pack.py`, `tests/test_rr26_compliance_pack.py`. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py` or product code. |
| Fix commit `f1cccb2` scope | Only `docs/compliance/{assistant-wording-rules,open-items,template-register}.md`, `scripts/compliance_pack.py` and `tests/test_rr26_compliance_pack.py`, all on the original list. So the full suite was not required in round 2 and was not run. |
| `tests/test_rr26_compliance_pack.py` + `tests/test_hygiene.py` (no key) | 57 passed. No other test imports the changed script or reads `docs/compliance`. |
| `scripts/compliance_pack.py --check` | exit 0 (committed files match the code) |
| Run with `RENEWALS_PARTNER_NAME` / `RENEWALS_NCB_GRACE_DAYS` set in the shell | Output unchanged, no leak; shell values restored afterwards |
| New tests on a `git archive origin/main` copy | Without the script: 2 failed, 18 errors. With the script but without the docs: 5 failed. They fail on base as required. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | 15/15 passed. Server stopped, port free. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (`f5520a9`), no conflicts |

### Earlier findings, each probe run again

| # | Earlier finding | Now |
|---|---|---|
| 1 | Register left out branch wording | **Fixed.** "ends tomorrow at midnight, on 25 Dec 2026", "ends today at midnight, on 25 Dec 2026", "The policy document is attached." (with `Document attached: DEMO-HDFC_ERGO-2026-000000.pdf`), lapsed marketing "If you renew within 90 days of the end date…" and "If you renew today…" are all in the register. `BRANCH_SENTENCES` and `test_every_declared_case_is_shown` fail when a case is dropped. Drift probes through `templates.render` (rewording the 1-day branch, the 0-day branch, the document sentence and the lapsed "today" branch) all make the register differ, so the test fails. |
| 2 | Wording rule 3 misstated where it is enforced | **Fixed.** It now cites `BANNED_WORDS` (`app/ai/render.py:26`), `ADVICE_AND_PRESSURE` (`app/ai/grounding.py:88`) and PRD FR-19. All three exist. |
| 3 | Variables typed by hand | **Fixed in method, with one new wrong entry** (finding 1 below). Variables are now found by changing each input and comparing the output. The renewal_lapsed default now says the NCB percent "only decides whether the No Claim Bonus line appears". The marketing variants list "number of insurers on the panel" and "days left to keep the bonus". When I injected a dealer-name line into `renewal_followup`, the generator picked up the new variable. |
| 4 | Lapsed sample contradicted the engine | **Fixed.** The register uses `grace - 3` (87) and shows "in the next 87 days". "60 days" is gone, and a test pins 87. |
| 5 | Guard narrower than the rule | **Fixed.** `\bcompliant\b`, `\bapproved\b`, fee/pricing/rate words and a ₹/Rs/INR pattern. Caught: "IRDAI-compliant", "non-compliant", "Approved.", "pre-approved by Meta", "a setup fee of 9", "₹500 per month", "Rs 500", "INR 1,000", "0.115 per delivered message". Not caught (see notes): "certified by IRDAI", "meets every Meta policy", "500 rupees a month", "costs 2 lakh a year", "commission of 3%". The docs contain none of these today. |
| 6 | Generator depended on the shell | **Fixed.** `_env()` clears `RENEWALS_*` and restores them; there is a test for it. The intro still names the partner through the constant `SAMPLE_PARTNER` rather than the setting (note C). |
| 7 | No open item for `person_followup` | **Fixed.** Open item 14 has the exact question, why it matters, and the PRD/code location, and there is a test for it. |

## Findings

1. **The register lists a variable that `policy_issued` does not have.** Under `policy_issued`, the generated "Variables" line includes "number of insurers on the panel". The probe swaps `templates._panel` for a two-entry dict. In `_policy_issued` that only changes the code-to-name lookup (`_panel().get(insurer, insurer)`, `app/channel/templates.py`): "HDFC ERGO" becomes "HDFC_ERGO". The panel size is never printed. Adding an insurer to the real panel leaves the message unchanged (checked). A compliance reader is told the policy message depends on how many insurers are on the panel, and that is false. This is the same class of error as earlier finding 3. Fix in `scripts/compliance_pack.py` (`variables_of`): give the panel probe two parts. First, the count: add an insurer and keep the existing names, labelled "number of insurers on the panel". Second, the name lookup: change only the display name of the record's insurer, labelled for example "insurer display name (panel file)". Add a test that `policy_issued` does not list the panel count.

## Notes (non-blocking; the writer may address them in the same round)

- A. **"Once for every branch of every template" is stronger than what is rendered.** `_ends_phrase` has three branches (N days, 1, 0), and the register shows all three only for `renewal_last_week` (default style). `renewal_first` (default) has no 0-day case. `renewal_followup` (both styles) has only the N-day case. The marketing variants of `renewal_first` and `renewal_last_week` drop the 1-day and 0-day cases (`_marketing_cases` slices `[:1]` and `[:2]`). The engine renders from `facts.days_left` for whatever step is due, so these are reachable when an operator sends early or late. Either render the three `_ends_phrase` branches for every reminder in both styles, or say in the intro which branches are shown once because they are shared. A new branch added to the code later (I tried a 2-day branch) is not caught, because no case renders it. That limit is acceptable, but the README could say so.
- B. Guard coverage. Consider adding `certif(ied|ication)`, `meets (the|all|every)`, `rupees?`, `lakh|crore` and `commission` to the pack's word guards. None of them appear in the docs today.
- C. The register intro hardcodes `SAMPLE_PARTNER = "Demo Motors Insurance Broking"`, while the wording uses `get_settings().partner_name` (the default `DEFAULT_PARTNER_NAME`). If the default changes, the intro goes stale and no test fails. Use the setting under `_env()`.
- D. The UTILITY "Why" line ("no prices, offers, urgency or request to buy") is the same on every template. That includes `payment_received`, which prints the amount paid, and `renewal_last_week` ("ends tomorrow at midnight"). Open item 4 covers the second. A per-template reason, or a note under open item 4, would read more accurately.

## Doc lines for the orchestrator

- RR-26 round 2: all 7 round-1 findings are fixed; one new accuracy defect: the `policy_issued` variables include "number of insurers on the panel", a mislabel from the panel-lookup probe. Expect round 3 to be a few lines in `scripts/compliance_pack.py` plus a regenerated `docs/compliance/template-register.md`. Round 3 needs the full no-key suite.
- Claude-mode demo_check and llm_smoke for this branch run in the separate local step (no key in the cloud gate VM).
