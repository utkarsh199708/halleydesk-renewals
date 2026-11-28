GATE PASSED

# Cloud gate, RR-78 fix branch `rr-fix-78-answer-library` (PR #29 stack), round 3

Checked out read-only at `271be4b` (detached `origin/rr-fix-78-answer-library`). Diff judged:
`git diff origin/rr-78-answer-library...HEAD`. `origin/main` and `origin/rr-78-answer-library` are both ancestors of HEAD.

## Results

| Check | Result |
| --- | --- |
| 1. Scope (`--stat`): 10 files, +925/-57: `app/ai/approved.py`, `app/ai/bounds.py`, `app/data/approved_answers/README.md`, `docs/approved-answers.md`, `tests/test_rr78_library_{corpus,data,router}.py` (all already on the parent vs main), new `tests/test_rr78_library_round{6,7,8}.py` | PASS: nothing outside the allowed list; no edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*` or `scripts/demo_check.py` |
| Previous finding 1 (authority: IRDA, licensed broker, government supervision/backed/scheme, insurance authority, official partner). All 8 original probes through `handle_inbound`, `RENEWALS_RULES_FIRST=on`, scripted `FakeClient`, run with no tool call and after `get_quotes` | PASS: 16/16 never reached the owner. `answered_by=simulated`, `approved.inside(...).ok == False`, `reply_blocked` audited with problems `fixed` and `unapproved_claim` |
| Previous finding 2 (grievance outcome promises: always sides with, make it right, money back). All 3 probes, both runs | PASS: 6/6 blocked, `reply_blocked` problems `fixed` and `promise` |
| Doc sentence correction (finding 1) | PASS: `docs/approved-answers.md` now lists IRDA, the insurance authority, watchdog, government backing and licence wordings, and calls the list best-effort with a known-gaps pointer |
| 2. Full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | PASS: 7898 passed, 0 failed, 0 errors, 334 s; no ui_smoke failures |
| `tests/test_hygiene.py` on its own | PASS: 35 passed |
| 3. Simulated demo_check (port 4651, 127.0.0.1, temp DB under /tmp, throwaway access code) | PASS: 15/15; server stopped |
| 4. New tests against base (`git archive origin/rr-78-answer-library` with the branch's test files copied in) | PASS: they fail on base and pass on branch. round6: 33 failed; round7: 134 failed; round8: 47 failed; data: 1 failed; router: 5 failed; corpus: 0 failed (its new rows are inside-checks that base already met through the parent's own review fix) |
| 4. Adversarial probes on the topics (16 new wordings, each with no tool call and after `get_quotes`; at least 3 per rule): Bima Bharosa/state-run, "the authorities oversee us", POSP-certified, "capped by law", "the government stands behind this", Hinglish "sarkar ne tay kiya", "will definitely go your way", "settle it in two days", "poora paisa wapas", cashless "you pay zero", zero dep "parts covered in full", IDV "highest in the market", identity "share the code", lapse "covered for 30 days" | PASS: 0 of 32 reached the owner. On a fixed topic, any reply other than the library's own wording is replaced, so wordings the lists do not name (for example "the government stands behind this") are stopped too |
| Test edits not weakened | PASS: every changed assertion in the corpus, data and router tests moves to the stricter behaviour (fixed topic gets the library answer, plus a `reply_blocked` row). The verbatim library answer still goes out as `answered_by=model` (router test) |
| 5. `git merge-tree --write-tree origin/main HEAD` | PASS: clean (tree `d846be1`), no conflicting files |
| Claude-mode demo_check and llm_smoke | NOT RUN here: no Anthropic key in this VM (`HALLEY_ANTHROPIC_API_KEY` not set). The separate local key step runs them |

## Findings

None blocking.

Observations (not regressions, non-blocking; the orchestrator may want follow-ups):

1. **Questions not read as a library topic are not bounded at all.** This is the documented precision-first matcher; main has no library, so the change makes nothing worse. Through the engine, with and without a tool call, the model's text reached the owner (`answered_by=model`) for:
   - "how do you make money?" → "…we are an IRDA-registered broker."
   - "are you paid by the insurer?" → "…the IRDA caps it for us…"
   - "do you earn from this?" → "…this service is government-backed."
   - "are you regulated by IRDAI?" → "Yes, we are an IRDAI-licensed broker."
   - "how do I escalate?" / "where do I escalate an issue?" / "I'm unhappy, who do I talk to?" → "you'll get your money back" / "they always side with the customer" / "will make it right for you"

   The doc's known gaps name only the identity and lapse matcher gaps, not these commission and grievance paraphrases. Possible follow-up (outside this fix's scope): widen the commission matcher ("paid by the insurer", "make money", "earn from") and the grievance matcher ("escalate", "unhappy … who do I"). Or run `bounds.AUTHORITY` and the global promise list on every model reply, not only on topic replies.
2. Nit: one docstring line in `tests/test_rr78_library_data.py` (the `FIXED` test) is longer than the 120-column style used elsewhere. Cosmetic.
3. Accepted precision cost (round 8 recommendation): a grounded own-case reply, such as "does my policy have zero dep?" answered from `get_quotes`, now gets the library answer rather than a tailored one. This is documented in `docs/approved-answers.md`.

## Doc lines the orchestrator may add (`docs/approved-answers.md`, known gaps)

* a commission or grievance question in other words ("are you paid by the insurer?", "how do you make money?", "how do I escalate?", "I'm unhappy, who do I talk to?") is not read as that topic (precision first, step 1), so the model's reply is not bounded by the library and an authority claim or outcome promise in it is not stopped by the library; follow-up: widen the commission and grievance matchers, or run the authority and promise checks on every model reply.
