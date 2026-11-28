GATE FAILED

# Gate report: RR-96 fewer messages (`rr-96-fewer-messages`), round 9

- **Head checked:** `45d073f` (detached).
- **Base:** `origin/main` at `e080923`. Main has moved 5 commits since round 8 (RR-136, the WhatsApp webhook route). None of them touch this branch's files.
- **Diff judged:** `git diff origin/main...HEAD`.
- **Gate:** opus / high, run as a separate session. I did not write this change and fixed nothing.
- **Fix round since round 8:** one commit, `45d073f`, which changes only `app/engine/send.py` (+11/−2). It addresses round-8 finding 3.

Everything that runs here is green. The gate still fails on round-8 finding 1: the ticket asks for at least 2 fewer billable messages in the demo journey, and the branch saves 1.
- No decision on this is recorded in the repo (`docs/`, commit messages) or in this gate's prompt.
- A writer round cannot clear it. It needs an orchestrator or founder decision.

## Results

| Check | Result |
|---|---|
| Files changed outside the writer's list (`git diff origin/main...HEAD --stat`, 17 files) | 3 files: `app/channel/whatsapp_cloud.py`, `scripts/compliance_pack.py`, `docs/compliance/template-register.md`. All 3 are unchanged since round 8 (`git diff 6e10960 HEAD` on them is empty); this is finding 2. The fix commit touched only `app/engine/send.py`, which is on the list. `app/engine/conversation.py` matches main. |
| Edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/demo_check.py, scripts/*smoke*, docs/KNOWN_ISSUES.md | None |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY`), run because this is round 5 or later | **6886 passed**, 0 failed, 0 skipped (291 s). The real-Chrome ui_smoke tests ran and passed in this VM. |
| tests/test_hygiene.py on its own | 35 passed |
| Test files that import send.py, the engine payment path or `app.api.policy` (28 files) | 2379 passed |
| Same key files on the tree merged with current main (`git merge-tree` result `b6fd62f`): rr96, rr136, rr18, engine, e2e_journey, rr26, hygiene, channel | 289 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed.** The server was stopped and the temp DB removed. |
| Demo thread over HTTP (`/api/sim/conversations/60/messages`) | 10 outbound messages, 2 of them templates (`renewal_first` and `payment_received_policy_issued`). The combined message's PDF link (now made by the public `pdf_link`) returns 200 `application/pdf` with `%PDF`. The same link with a changed signature returns 403, with no token 403, and against another policy id 403. |
| `scripts/message_count.py --golden` | Demo journey: 11 → 10 messages, 3 → 2 templates, **saving 1**. Golden set (68 conversations): 233 → 232, saving 1. |
| EG deterministic (`scripts/eval_run.py --mode simulated`) | PASS, 100%, every check 0 failed. I deleted the generated report files; nothing was committed. |
| The branch's new tests against a `git archive origin/main` copy | Without a shim the file fails to import (`MAX_TEXT` is missing). With a `MAX_TEXT = 4096` shim, 18 fail on main and 7 pass on main. The 7 guard behaviour main already has. All of them pass on the branch. |
| Gate probes for the fix, through the real engine payment path (5) | 5/5 pass on the branch; 2 fail on main, as expected (see below) |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `b6fd62f`). The branch is 5 commits behind main, and none of them overlap. |
| Claude-mode demo_check and llm_smoke | **Not run here**: there is no Anthropic key in this VM. A separate local step runs them. |

## Previous findings, re-probed

1. **Still open (blocking): the demo journey saves 1 message, and the ticket asks for at least 2.**
   - Probe: `scripts/message_count.py --golden` gives demo 11 → 10 and golden set 233 → 232.
   - The only lever left is the combined payment+policy template. The "answer + card in one interactive message" bullet is still not delivered.
   - No decision is recorded.
2. **Unchanged; needs sign-off (recommended yes): 3 files outside the list.**
   - `scripts/compliance_pack.py` and `docs/compliance/template-register.md` (RR-26).
   - `app/channel/whatsapp_cloud.py` (RR-18).
   - All 3 are byte-identical to round 8. They are forced by `test_rr26_compliance_pack.py` and by RR-18's template-name test, and both of those pass.
3. **Fixed: `send.py` no longer imports the private `conversation._document_link`.**
   - `_combined_receipt` now does a lazy `from app.api.policy import pdf_link`, the same public helper `conversation.py` and `app/ai/tools.py` use. It wraps the call in a local `_signed_document_link`, which returns None on failure.
   - The behaviour matches round 8. Probes, all through `handle_payment_event` after driving a renewal to payment pending:
     - **`pdf_link` raises:** the combined template still goes out, with no `document_url`. The wording adapts: "The policy document is attached." is added only when a link exists (`templates.py:360`). This is the same as `_document_link` returning None before.
     - **`app.api.policy` cannot be imported:** the combined path returns None. The owner gets `payment_received` then `policy_issued`, so the receipt is kept.
     - **Spy on `pdf_link`:** it is called once, with the issued policy's id. The message carries `/api/policies/<id>/pdf?t=…`, and that link validates over HTTP (see the results table).
     - **`pdf_link` returns a non-string:** it is turned into a string. One combined message goes out.
     - **Source check:** `app/engine/send.py` has no import from `app.engine.conversation`, and `app.engine.send` imports on its own.

Nothing new is outside scope this round. The fix commit is 13 lines in `app/engine/send.py`.

## Findings

1. **Blocking (decision needed, not a writer fix): the acceptance criterion "at least 2 fewer billable messages in the demo journey" is not met.**
   - The branch saves 1: demo 11 → 10 messages and 3 → 2 templates; golden set 233 → 232.
   - The "answer + card in one message" bullet was dropped in round 8.
   - The orchestrator or the founder must choose one of two options:
     - restate the criterion as a saving of 1 and record the dropped bullet in the ticket; or
     - approve a demo-flow or wording change, with founder sign-off on the demo-script steps.
   - Once the first option is recorded, this branch would pass as it stands: every technical check is green.
2. **Sign-off needed (non-blocking if approved, recommended yes) on 3 files outside the list:**
   - `scripts/compliance_pack.py` and `docs/compliance/template-register.md` (RR-26);
   - `app/channel/whatsapp_cloud.py` (RR-18).

Notes N2, N3, N4, N6 and N7 from round 7 still stand.
- Round-8 finding 3 is closed.
- N6 (EG deterministic 100%) was re-checked this round.

## Doc lines for the orchestrator to add

- KNOWN_ISSUES (the orchestrator adds these, not this gate):
  - RR-96 saves 1 billable message per instant-issue renewal: the receipt and the policy message become one utility template.
  - The answer+card merge was left out, because it labelled the rule-made price card as the model's and tripped the RR-25 stop guard.
  - Owners who chose Hindi or Marathi get no saving, because the combined template has no translation.
- Go-live checklist: get Meta approval for `payment_received_policy_issued_document` and `payment_received_policy_issued`.
