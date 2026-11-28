GATE PASSED

# Cloud gate: RR-74 Hindi (branch `rr-74-hindi`), round 3

Judged commit `8bd5881` (detached, read-only). Base: `origin/rr-16-scheduler` at `6dcfb6a`, fully merged into the branch. Diff: `git diff origin/rr-16-scheduler...HEAD`.

**This pass covers the no-key checks only.** This VM has no Anthropic key. The Claude-mode demo_check and llm_smoke were NOT run here; a separate local step runs them. Previous finding 1 is about exactly those two checks, so it stays open until that local step reports.

## Results

| # | Check | Result |
|---|-------|--------|
| R1 | Previous finding 1: Claude-mode demo_check 15/15 and llm_smoke PASS | **Not runnable here** (no key). Deferred to the local Claude-mode step. |
| R1b | What changed since round 2 | Only three merges of the parent (`d7729fe`, `19f95f7`, `8bd5881`). `git show --remerge-diff` shows no hand-made changes in any of them. The writer's code (`5c9db4b`, `db0ff9d`) has not changed. |
| 1 | Diff scope (`--stat`, 11 files, +848/-3) | OK. Ten files are on the allowed list. `app/engine/conversation.py` is not on the list: 2 additive hooks, 10 lines (see note A). No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py, agent/prompt/router, quotes, payments, web. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **4229 passed**, 0 failed, 0 skipped, 105 s. The real-Chrome ui_smoke tests ran and passed. |
| 2b | tests/test_hygiene.py alone | **35 passed** |
| 2c | New tests (test_rr74_languages.py, test_rr74_remembered.py) + hygiene | 70 passed |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed** (0.2 s). Server stopped. |
| 4a | New tests on base (`git archive origin/rr-16-scheduler`) | Both files fail at collection (`app.i18n` is missing on base). Expected. |
| 4b | New tests on the branch with base `conversation.py` swapped in | 12 failed / 23 passed. The lock and typed-request tests really depend on the conversation hook. |
| 4c | New tests on the branch with base `templates.py` swapped in | Template tests fail (`('hi','renewal_first')` and others). The template hook is really tested. |
| 4d | English/Hinglish output unchanged when no language is chosen | **Byte-identical.** Base server (4652) and branch server (4651) ran the same script: 12 renewals × (remind, View policy details, Hinglish text, English question, remind later, talk to a person), 172 message bodies. The only differences are port numbers and signed tokens (expiry 1 s apart). After masking URLs the transcripts are identical. |
| 4e | Adversarial HTTP probes (below) | All rules behave as stated |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0, tree `c810321`), no conflicting files. The parent `rr-16-scheduler` is not yet in main. |

### Adversarial probes (real HTTP path: `/api/sim/conversations/{id}/inbound` on the simulated server)

Rule "a short typed request shows the choose-language card":
- `hindi`, `language`, `Bhasha`, `भाषा`, `हिंदी में`, `मला मराठी पाहिजे` all show the card (rows `lang:en/hi/mr`). The card is in the owner's current language.
- `Which language is the policy document in?` and `I don't want hindi please` (5+ words) do not show the card; they go to the normal path.
- `STOP hindi` goes to the stop-confirmation card, not the language card, so opt-out keeps priority.

Rule "a tap stores and confirms only a valid choice":
- `lang:fr`, `lang:hinglish`, `lang:` (empty), `lang:HI` all return no messages; language stays `en`; nothing is locked.
- `lang:hi` replies with a Hindi confirmation; stored `hi`, locked. `lang:en` afterwards replies with an English confirmation; stored `en`, still locked.
- A tap on a renewal that does not exist returns 404.

Rule "a picked language is not overwritten by detection":
- With `hi` locked, `what is the price?`, `Hello I want English only` and `मला मराठी पाहिजे` all leave `hi` stored.
- With `en` locked, `kitna paisa lagega bhai` leaves `en` stored (but see note B).

Opted-out owner (STOP, then confirm): typed `hindi`, tap `lang:hi` and tap `choose_language` each get only the "Messages are stopped" line. The language is not stored and no card is sent.

## Findings

None that block this cloud gate. Previous finding 1 cannot be checked in this VM; the local Claude-mode step must confirm demo_check 15/15 with Claude healthy and llm_smoke PASS.

### Notes (non-blocking; for the orchestrator and the writer's report)

A. **Scope:** `app/engine/conversation.py` is not on the file list. It gets two additive hooks (10 lines):
   - (1) skip the per-message `UPDATE renewals SET language` when the owner's choice is locked;
   - (2) a short typed language request sends the choose-language card and returns before the assistant.

   The wave brief allows "additive hook lines elsewhere", and `rr-bug-engine-optout` owns this file. merge-tree with main is clean today. The writer's report must describe these lines.

B. **The lock covers storage, not the reply in the same turn.** `conversation.py:528` still passes the language detected from that one message to the assistant. After an owner picks English, a Hinglish message gets a Hinglish reply; later cards are English. When `hi` or `mr` is locked, the assistant gets `en`: the assistant is never in Hindi or Marathi, because agent.py and prompt.py are off-limits. The ticket's "assistant in that language" is not delivered by this branch.

C. **Only part of the cards are translated:** 46 of 140 card keys in each of the hi and mr tables; 94 fall back to English. On a Hindi-locked renewal the policy-details card mixes languages mid-sentence. Example: "Here is what I have on record: … Current policy: HDFC ERGO, कॉम्प्रिहेंसिव, with zero depreciation और roadside assistance". Untranslated keys include addon.*, break.*, compare.*, cover.*, closed.*, help.claims and others.

D. **No button opens the card.** The only way in is typing a short request such as "hindi". The module docstring says so.

E. **Every Hindi and Marathi string is "pending native-speaker review".** The CIS is a hook only (`cis_path` returns the insurer's registered path or None). No insurer terms are invented.

## Doc lines the orchestrator may add (docs/KNOWN_ISSUES.md; not edited here)

- RR-74: Hindi/Marathi strings are all pending native-speaker review. Do not enable for real owners before review.
- RR-74: Only 46/140 card keys are translated for hi and mr. The rest fall back to English, so cards can mix languages mid-sentence.
- RR-74: The assistant still answers in English or Hinglish only (agent/prompt were out of scope). A locked language does not set the assistant's reply language for the turn.
- RR-74: The choose-language card is reachable only by typing a short request ("hindi", "marathi", "language", "bhasha", "भाषा"). No button offers it yet.
- RR-74: Claude-mode demo_check and llm_smoke for this branch are run by the local step, not the cloud gate.
