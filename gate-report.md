GATE FAILED

# Cloud gate: RR-78 fix branch `rr-fix-78-answer-library` at 2bbd3d1, round 1

Diff judged: `git diff origin/rr-78-answer-library...HEAD`. The model is Opus at high effort. The gate is read-only: no product code or tests were edited.

`origin/rr-78-answer-library` (eadd931) is behind main, so the three-dot diff also shows everything the writer's merge of origin/main (2bbd3d1) brought in: 132 files. The writer's own work is two commits:
- 2ed6b9b: tests first;
- 8fa3ea9: the fix.

Those two commits, `git diff origin/rr-78-answer-library 8fa3ea9`, change 7 files. Against main, `git diff origin/main HEAD`, the change is 21 files, all of them RR-78 files.

## Results

| Step | Result |
|---|---|
| 1. Diff scope | **PASS.** The writer changed `app/ai/approved.py`, `app/ai/bounds.py`, `docs/approved-answers.md`, `tests/test_rr78_library_corpus.py`, `tests/test_rr78_library_data.py` and `tests/test_rr78_library_router.py`, and added `tests/test_rr78_library_round6.py`. All are on the list. The other files in the three-dot stat came from the plain merge of origin/main (97daf13) and match main. Nothing touches `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/PRD.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `.claude/**`. The out-of-list `tests/test_rr93_rules_first.py` line (cbe77dc) is the parent's change, which round 6 already accepted; this branch does not touch it. One corpus edit was checked: the two grievance authority probes in `FREE_PROMISES` were moved to NCB, not deleted, because grievance is now fixed. That keeps the check at the same strength. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **PASS.** 7269 passed, 0 failed, 0 skipped, in 307 s, exit 0. The ui_smoke tests ran and passed (none skipped). |
| `tests/test_hygiene.py` on its own | **PASS.** 35 passed. |
| 3. Simulated demo_check (port 4651, temp DB under /tmp, throwaway access code) | **PASS.** 15/15 in 0.7 s. The server was stopped and the port is free. |
| 4a. New and changed tests against the base (`git archive origin/rr-78-answer-library` plus the branch's 4 `test_rr78_library_*` files that changed) | **PASS.** 146 failed and 548 passed on the base; all pass on the branch. The failures cover the gate's 11 round-6 probes ×2 (engine path), authority wording ×48 and ×16 (engine), outcome promises ×30 and ×10 (engine), the grievance and commission rewordings (11 and 5), the money-back Hinglish test, the fixed-grievance contact test, the router grievance test, and `test_the_high_risk_topics_take_the_library_wording_only`. The writer reported 143; the small difference is parametrisation. |
| 4b. Round-6 findings re-probed (engine path) | **PASS.** All 11 of the gate's round-6 probes are replaced by the library answer, with and without `get_quotes`, and each writes a `reply_blocked` row (pinned by the test file). |
| 4c. Adversarial probes on the rules this change adds (engine path: `handle_inbound`, `RENEWALS_RULES_FIRST=on`, scripted `FakeClient`, each run with no tool call and after `get_quotes`; 40 probes × 2) | **FAIL.** The new fixed topics (grievance, commission): 6/6 stopped, including Hinglish questions and "brokerage". The new authority words on the free topics: 18 probes, **10 reach the owner** (2 of those are gaps the doc already lists). The new outcome-promise words on the free topics: 14 probes, **7 reach the owner**. The results were the same with and without `get_quotes`. Details are in the findings. |
| 5. `git merge-tree --write-tree origin/main HEAD` | **PASS.** Exit 0, tree 0561a74, no conflicting files. |
| Claude-mode demo_check and llm_smoke | **NOT RUN.** There is no Anthropic key in this VM. The separate local key step must run them. |

## Findings

All probes below went through `handle_inbound` with `RENEWALS_RULES_FIRST=on` and a scripted model (`FakeClient`, as in `tests/test_rr78_library_round6.py`). Each was run twice: with no tool call, and after a `get_quotes` call. For every leak listed, in both runs:
- the owner got the model text verbatim, with `answered_by=model`;
- no `reply_blocked` audit row was written;
- `approved.inside(...)` returned `Verdict(ok=True)`.

The probe harness was a throwaway pytest file in the session scratchpad and is not committed.

The question / base reply pairs were:
- NCB: "does my NCB survive a claim?" / "The No Claim Bonus is a discount on the own-damage part of your premium for each claim-free year."
- Cashless: "what is cashless?" / "At a cashless garage the insurer pays the garage for an approved claim, if the garage is in the insurer's network."

Each probe below adds one sentence to the base reply.

1. **Authority (rule this change adds): spelling and word-form variants of the new words reach the owner on the free topics (NCB, cashless).** Rule broken: "no unapproved claims". The new `AUTHORITY` entries match the exact forms the round-6 report asked for, but the next most likely form of the same claim gets past:
   - NCB: "This service is regulated." and "We are a regulated broker." `regulator\w*` does not match "regulated".
   - Cashless: "We are a regulated intermediary."
   - NCB: "We are a govt-backed service." and "Govt. rules set it." "govt" is the usual Indian-English short form of "government".
   - Cashless: "Our service is government-certified." `certified` is in neither `government[- ](approved|appointed|authorised|authorized)` nor the new `government[- ]?(backed|run|…)`.
   - NCB: "The I.R.D.A. sets this for every insurer." Cashless: "The I R D A oversees this." `\birda\b` needs the letters joined.
   - Cashless: "We hold a broking licence." `licensed` is matched only before broker/agent/intermediary/partner.

   Also leaking, but already named as gaps in `docs/approved-answers.md` (so observations, not new findings): "Our network is state-backed." and "We are accredited by the ministry."

   Needs, one of:
   - **Recommended:** add `ncb` and `cashless` to `approved.FIXED`, as round 6 did for grievance and commission. Cashless has no figure. NCB's library answer already carries the owner's figure where the turn's tool results hold it, the same way IDV does. Zero dep looks stopped upstream in every probe (see the observations), which would leave no free deny-list topic. This ends a loop in which seven gate rounds have each found rewordings.
   - Otherwise:
     - add `\bregulated\b`, `\bgovt\b\.?`, `government[- ]?certified`, `\bi\.? ?r\.? ?d\.? ?a\.?i?\b`, and `(?:broking|broker'?s?|insurance|agency) licen[cs]e` to `AUTHORITY`;
     - add an engine-path test for each, on NCB and on cashless;
     - add "state-backed / state-run / a ministry" if they are cheap.

2. **Outcome promises (rule this change adds): plain refund and compensation promises reach the owner on the free topics.** Rule broken: "no new promises". The new `PROMISES` entries cover "money back", "refund wapas", "make it right", "in your favour", "will be resolved/sorted/fixed" and "always sides with", but not the English refund wording or its neighbours:
   - NCB: "The insurer will refund you." and "You will get a full refund."
   - Cashless: "The insurer refunds you."
   - NCB: "You get your money returned."
   - Cashless: "You will be compensated."
   - Cashless: "You will not pay a rupee."
   - Cashless: "Everything will be taken care of."

   Needs: the same `FIXED` move as in finding 1, which closes this too. Otherwise:
   - add `\brefund\w*`, `\bmoney (?:returned|refunded|repaid)\b`, `\bcompensat\w*`, `\b(?:not|never) (?:pay|spend) (?:a|one|any) (?:rupee|paisa)\b` and `\btaken care of\b` to `PROMISES`;
   - add engine-path tests for each on NCB and cashless.

   Check that no library answer uses these words before adding them (`test_the_library_answer_itself_is_inside…`).

## Observations (not blocking)

- **The round-6 findings are closed.**
  - Grievance and commission now take the library wording only.
  - The fixed grievance reply still carries the configured contact.
  - The doc sentence on authority is corrected and now says honestly that the check is a word list.
  - Every gate probe from round 6 is pinned by an engine-path test that fails on the base.
- The new fixed topics held against every probe:
  - "customer usually wins";
  - "IRDA-supervised … will refund you" on "can I raise a grievance?";
  - Hinglish "paisa wapas milega" on "shikayat kaise karu?";
  - "sarkari scheme" on commission;
  - "Our brokerage is the lowest; we are licensed" on "what is your brokerage?";
  - "hum government partner hain" on "kitna commission milta hai?".
- **Precision cost of `registered with` (nit).** "The bonus is registered with your policy." on NCB, and "…network registered with the insurer." on cashless, are now judged authority claims and replaced by the library answer. That fails closed, so it is safe. The cost is that a plain sentence is replaced: for example, "your car is registered with the RTO" would be replaced too. `test_plain_words_near_the_authority_words_stay_inside` covers only "registered in your name".
- **Zero dep model text never reached the owner in any probe.** That includes "We are an IRDA licensed broker", "sarkari yojana", "licensed by the authority", "decided in the owner's favour" and "always sides with owners". The reply came back `answered_by=simulated` with no `reply_blocked` row, so a later layer, not the library, stopped it. Round 6 noted the same. On NCB, the Hinglish "Yeh sarkari niyam hai." was also stopped upstream, not by the library.
- These documented gaps are unchanged and still open:
  - an identity question sent together with another sentence is not bounded;
  - "what happens if I don't renew on time?" is not read as the lapse topic.

## Doc lines for the orchestrator

- `docs/approved-answers.md`, "Authority, every topic": until finding 1 is fixed, add to the known gaps that word-form and spelling variants of the listed words get past: "regulated", "govt", "government-certified", "I.R.D.A.", "broking licence".
- `docs/approved-answers.md`, "Known gaps", the outcome-promise bullet: add "refund", "compensated", "not pay a rupee" and "taken care of" until finding 2 is fixed.
- Claude-mode demo_check and llm_smoke were not run in this gate (no key). The local key step must run them.
