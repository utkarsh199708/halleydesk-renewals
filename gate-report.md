GATE FAILED

# Gate report: RR-96 fewer messages (`rr-96-fewer-messages`), round 10

- **Head checked:** `928d631` (detached).
- **Base:** `origin/main` at `5c655c5`. The merge base equals `origin/main`, so the branch is 0 commits behind main.
- **Diff judged:** `git diff origin/main...HEAD`.
- **Gate:** opus / high, run as a separate session. I did not write this change and fixed nothing.

## What changed since round 9 (`45d073f`)

There is one commit, `928d631`: a merge of `origin/main`.
- It brings in RR-80 premium segment, RR-12 Tata fit, RR-135 answered-by, RR-136 webhook and the RR-57 eval judge.
- It is a clean merge. `git show --cc` shows no hand-resolved hunks.
- The writer's own diff is byte-identical to round 9. `git diff e080923...45d073f` and `git diff origin/main...HEAD` differ only in hunk line offsets in `templates.py` and `send.py`, because main added lines above them.
- There are no new writer commits and nothing new outside scope.

Main changed four files that this branch also touches:
- `cards.py`: the RR-12 price card goes through `cards_tata` behind `RENEWALS_TATA_FIT`.
- `send.py`: RR-135 adds `answered_by_kind`.
- `templates.py`: `HANDOFF_CALL_LINE`.
- `test_engine.py`.

So this round I re-measured everything with `RENEWALS_TATA_FIT` both off and on.

## Results

| Check | Result |
|---|---|
| Files outside the writer's list (17 files changed) | The same 3 as rounds 7–9, all byte-identical to round 9: `app/channel/whatsapp_cloud.py`, `scripts/compliance_pack.py`, `docs/compliance/template-register.md` (finding 2). `app/engine/conversation.py` and `reminders.py` match main. |
| Edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/demo_check.py, scripts/*smoke*, docs/KNOWN_ISSUES.md | None |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY`), run because this is round 5 or later | **7165 passed**, 0 failed, 0 skipped (321 s). The real-Chrome ui_smoke tests ran and passed in this VM. |
| tests/test_hygiene.py on its own | 35 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed** in 0.5 s. I stopped the server: `run.py` and its child `python -m app`. Port 4651 is down and the temp DB is removed. |
| Demo thread over HTTP (`/api/sim/conversations/60/messages`) | 10 outbound messages, 2 of them templates (`renewal_first` and `payment_received_policy_issued`). The combined message is `answered_by=system`, `answered_by_kind=rules` (RR-135), the same as `renewal_first`. Its PDF link returns 200 `application/pdf` starting `%PDF`. A tampered token returns 403, and no token returns 403. |
| `scripts/message_count.py --golden` (branch) | Demo journey: 11 → 10 messages and 3 → 2 templates, **saving 1**. Golden set (68 conversations): 233 → 232, saving 1. |
| The same script on a clean `git archive origin/main` | Demo 11 messages / 3 templates; golden set 233 / 66. This matches the branch's rebuilt baseline. |
| `RENEWALS_TATA_FIT=1` (new from main), measured in process, branch vs main | Demo 13 → 12 (saving 1). Golden set 277 → 275 (1 combined + 1 long-text pack). No outbound bubble is over its limit: text ≤ 4,096; list, buttons and templates ≤ 1,024. |
| Owner-visible wording, branch vs main, all 69 threads (the demo plus 68 golden), TATA_FIT off and on | The words are identical. The only difference is the random simulated payment reference (`DEMO-PAY-xxxxxx`). Golden conversation 47 with TATA_FIT on goes from 3 card bubbles to 2: text 1,129 characters, then the list at 788. |
| EG deterministic (`scripts/eval_run.py --mode simulated`) | PASS, 100%: all 11 checks, 0 failed. I deleted the generated report files; nothing was committed. |
| The branch's new tests against a `git archive origin/main` copy (with a `MAX_TEXT = 4096` shim, because the file does not import without it) | 17 fail on main and 8 pass on main. Round 9 had 18 and 7. The difference is `test_the_counting_script_tallies…`: it passes on main here only because I copied the branch's script into that tree. The other 7 guard behaviour main already has. All 25 pass on the branch. |
| Gate probes through the real engine payment path and `cards._messages` (24) | 23 pass. 1 failed because my expectation was wrong: on main the stop guard behaves the same way (see below). |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `34907ed`). |
| Claude-mode demo_check and llm_smoke | **Not run here**: there is no Anthropic key in this VM. A separate local step runs them. |

### Probes this round

- **Same-minute boundary** (the policy's `issued_at` shifted from the payment's `paid_at`): gaps of 59 s and 60 s get the combined message; 61 s and 3,600 s keep `payment_received` then `policy_issued`.
- **Unparseable `issued_at`:** both messages are kept, and the error is logged rather than raised.
- **Issued 30 s *before* the payment:** the RR-25 stop guard ("a policy was issued without a confirmed payment") pauses all sending, on the branch and on main alike. The branch adds one extra `send_refused` row for the combined attempt, then falls back. My probe had expected the combined message, so it was wrong, not the branch.
- **`RENEWALS_TATA_FIT=1`:** the combined message still goes out, and every bubble validates.
- **Owner language `hi` and `mr`:** both messages are kept and no combined message is sent. This is the expected fallback, already noted in KNOWN_ISSUES.
- **The same paid callback twice:** no second combined message and no extra bubble.
- **Plain text of 4,096, 4,097, 8,193 and 12,000 characters:** every piece is ≤ 4,096, the words are unchanged, and the piece count is minimal.
- **A list card whose closing paragraph is 1,000, 1,024, 1,025 or 3,000 characters:** the controls are only on the last bubble, that bubble is ≤ 1,024, the words are unchanged, and there are never more bubbles than on main.
- **One "word" longer than 1,024 characters** (9,000 × `x`, or a 1,500-character URL in the closing paragraph of a button card): every character is kept. But the hard cut inside the word becomes a space when the branch rejoins the pieces (`_text_pieces`: `" ".join(pieces[:-1])`). Main hard-cuts the same word across separate bubbles, so neither tree keeps it whole. This is not a regression and no real template or card has such a word (note N8).

## Previous findings, re-probed

1. **Still open (blocking): the demo journey saves 1 message, and the ticket asks for at least 2.**
   - Re-run: `message_count.py --golden` gives demo 11 → 10 and golden 233 → 232, and the clean-main run confirms the baseline. With TATA_FIT on, the demo still saves only 1.
   - No decision is recorded: not in `docs/`, not in any commit message on main or on the branch, and not in this gate's prompt.
2. **Unchanged; needs sign-off (recommended yes): 3 files outside the list.**
   - `scripts/compliance_pack.py` and `docs/compliance/template-register.md` (RR-26).
   - `app/channel/whatsapp_cloud.py` (RR-18).
   - All 3 are byte-identical to round 9 (`git diff 45d073f HEAD` on them is empty). The tests that force them pass.

Nothing new is outside scope this round.

## Findings

1. **Blocking (decision needed, not a writer fix): the acceptance criterion "at least 2 fewer billable messages in the demo journey" is not met.**
   - The branch saves 1: demo 11 → 10 messages and 3 → 2 templates; golden set 233 → 232. With `RENEWALS_TATA_FIT=1` it is demo 13 → 12 and golden 277 → 275.
   - The "answer + card in one interactive message" bullet was dropped in round 8, because it labelled the rule-made price card as the model's and tripped the RR-25 stop guard.
   - The orchestrator or the founder must choose one of two options:
     - restate the criterion as a saving of 1 and record the dropped bullet in the ticket; or
     - approve a demo-flow or wording change, with founder sign-off on the demo-script steps.
   - Once the first option is recorded, this branch passes as it stands: every technical check is green, and the merge with current main is clean.
2. **Sign-off needed (non-blocking if approved, recommended yes) on 3 files outside the list:**
   - `scripts/compliance_pack.py` and `docs/compliance/template-register.md` (RR-26);
   - `app/channel/whatsapp_cloud.py` (RR-18).

Notes N2, N3, N4, N6 and N7 from round 7 still stand. N6 (EG deterministic 100%) was re-checked this round.

New note N8 (non-blocking, behaviour main already has): when one whitespace-free word is longer than 1,024 characters and sits in the closing paragraph of a card with controls, `_text_pieces` rejoins its hard-cut pieces with a space. Main splits the same word across bubbles. Every character is kept on both trees.

## Doc lines for the orchestrator to add

- KNOWN_ISSUES (unchanged from round 9; the orchestrator adds these, not this gate):
  - RR-96 saves 1 billable message per instant-issue renewal: the receipt and the policy message become one utility template.
  - The answer+card merge was left out, because it labelled the rule-made price card as the model's and tripped the RR-25 stop guard.
  - Owners who chose Hindi or Marathi get no saving, because the combined template has no translation.
- Go-live checklist: get Meta approval for `payment_received_policy_issued_document` and `payment_received_policy_issued`.
