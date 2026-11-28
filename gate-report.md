GATE FAILED

# Cloud gate: RR-86 sales pack (`rr-86-sales-pack`), round 1

Change judged: `git diff origin/main...HEAD` at `b1802dc` (one commit, base `b9be754`). Only docs, no code. Checked out read-only; nothing on the branch was changed.

Not run here: the Claude-mode demo_check and llm_smoke (this VM has no Anthropic key, so a separate local step runs them). Every suite below ran with `env -u ANTHROPIC_API_KEY`.

## Results

| # | Step | Result |
|---|---|---|
| 1 | Scope (`--stat`) | PASS. 6 new files, all under `docs/sales/`: proposal.md, commercial-model.md, deck-outline.md, why-not-binary-semantics.md, vp-reply-skeleton.md, open-questions.md (246 lines added). No file outside the allowed list. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, docs/PRD.md, scripts/*smoke*, scripts/demo_check.py or any product code. |
| 2a | Full no-key pytest | PASS. `4036 passed in 128.75s`: 0 failed, 0 skipped, 0 errors. The real-Chrome ui_smoke tests did not fail here. |
| 2b | `tests/test_hygiene.py` on its own | PASS. 35 passed. Its banned-name, key-shape and own-machine-path scans walk the whole repo, new docs included. |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB under /tmp, throwaway access code | PASS. 15/15 ("All 15 steps passed in 0.2 s"). The server was stopped afterwards and port 4651 was confirmed closed. |
| 4 | New tests: fail on base, pass on branch | N/A. The branch adds no tests, and none could be added: the writer was allowed to change `docs/sales/**` only. Instead, the doc rules were tested with adversarial scans (below). |
| 4b | Adversarial checks of the rules this change adds (docs only) | No price rule: PASS. Synthetic-only / no contacts: PASS. Competitor claims marked "verify before use": FAIL (finding 1). Every factual claim backed by the repo: FAIL (finding 2). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean, tree `fec8fac…`, no conflicting files. origin/main (`acd0163`) has moved past the branch base; it still merges cleanly. |

### Adversarial checks run (step 4b)
- **No price.** Searched for `₹`, `Rs`, `INR`, `$<digit>`, `%`, lakh or crore, and any number of 2 or more digits. Also searched for number words (one…ten, hundred, thousand, half, double, free, zero, rupee, dollar, usd) and for price, cost, fee, discount and rate. Every fee, discount or pricing line is `TBD (founder)` or a token (`{{PILOT_FEE}}` ×7, `{{PER_RENEWAL_FEE}}` ×2, `{{SETUP_FEE}}`, `{{PILOT_DISCOUNT}}`, `{{ROLLOUT_PRICING}}`). The only numbers are PRD section 15 pilot facts: 90 days, 1,000 reminders, 1 in 5 hold-out, 15 minutes, 10 seconds, 50 owners, weeks 0 to 13. None is commercial. No token is defined in code.
- **Synthetic only.** No `@`, `+91`, URL or `www.` anywhere in docs/sales. The only people named are the synthetic cast and "Demo Motors Insurance Broking". No logos. The car maker is not named.
- **Claims match the sources.** Each deck slide and claim-table row was checked against the PRD (sections 1, 2, 7.4, 8, 15, 17, 18), docs/demo-script.md, KNOWN_ISSUES items 4 and 13, docs/v2-adapter-contract.md and docs/security/data-flow.md. All match, apart from findings 1 and 2. The deck has exactly 10 slides, each with a title, a speaker line, bullets and a source. The writer correctly cites PRD **section 15** for the pilot; the task prompt's "section 11" is the architecture section.
- **VP reply.** vp-reply-skeleton.md has seven numbered headings, each "TBD from the founder's email". It says the pitch/ report and the VP's email are not in the repo. It invents no content from them.

## Findings

1. **The "why not" answer makes claims about the competitor that are not marked "verify before use"** (`docs/sales/why-not-binary-semantics.md`, line 6). The writer's rule was: only claims that can be checked, each marked "verify before use", and no claims about the competitor itself. The scripted paragraph opens "They are an established company and you should talk to them". It also says "If you want a full policy-administration platform, that is a different purchase", which describes what the other company sells. Neither is marked, and neither is in the C1–C4 table. Fix: drop both, or move them into the claims table as C5/C6 marked "verify before use", and keep the spoken paragraph about our own product only.
2. **The commercial model cites a module that is not on main** (`docs/sales/commercial-model.md`, line 25): "Usage in the product is metered by the billing module (`app/billing`)". `app/billing` does not exist on origin/main. It exists only on the unmerged branch `origin/rr-84-billing-usage`. A sales document states it as a fact about the product. Fix: remove the line, or mark it "planned (rr-84, not merged)".
3. (nit) Messaging cost is described in three different ways. `commercial-model.md` line 15 says "billed to the broker's own WhatsApp account per the proposal", and slide 9 says "Messaging billed on the broker's own account". But `proposal.md` line 46 says "Messaging costs and who pays them: TBD (founder)", and open-questions #3 asks who pays. PRD section 15 supports the first ("their bill from Meta"), so the proposal should say the same. The "at cost" wording on line 15 is a commercial term and should be TBD (founder).
4. (nit) `commercial-model.md` line 16: "Hosting in India | included for the pilot" states a commercial inclusion as settled. The PRD says only that Halley Desk provides the hosting, not that it is free of charge. Make the basis "included or separate: TBD (founder)".
5. (nit) `commercial-model.md` line 28 calls `{{PILOT_FEE}}` "an environment variable name". It is a template token. Either name real variable names (for example `SALES_PILOT_FEE`, set nowhere in the repo) or call them tokens.

## Doc lines for the orchestrator
- None for docs/KNOWN_ISSUES.md: this branch changes no behaviour.
- Note for the orchestrator: the task prompt for RR-86 cited "PRD section 11" for the pilot. The pilot is PRD section 15 (section 11 is architecture). Fix the template for later sales or pilot tasks.
- Still pending: the Claude-mode demo_check and llm_smoke for this branch, run by the local step (no key here).
