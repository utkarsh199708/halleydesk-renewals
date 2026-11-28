GATE FAILED

# Cloud gate: RR-96 fewer messages (`rr-96-fewer-messages`), round 3

- **Commit gated:** `22c7e72`.
- **Base:** `origin/rr-16-scheduler` at `6dcfb6a`. `origin/main` at `0fc5910` is also merged into the branch.
- **Run:** opus / high, no Anthropic key.
- **Not run here:** Claude-mode demo_check and llm_smoke. A separate local step runs them.

All technical checks are green. The gate fails only because the two decision items from round 2 are still open: findings 1 and 2. Neither one can be fixed by another writer round. They need an orchestrator or founder decision.

## Results

| Check | Result |
|---|---|
| Round-2 finding 1 (saving of at least 2 messages in the demo journey) | **Still open.** The demo journey goes from 10 messages to 9 (a saving of 1), with the flag off or on. |
| Round-2 finding 2 (`app/engine/conversation.py` edited without approval) | **Still open.** Same +13/−3 hook and `import contextlib`. No approval is recorded. |
| Round-2 finding 3 (weak `A or B` assert) | **Fixed** in `6e6dfe6`. The test now filters messages by exact text, checks the kind is `["text"]`, and asserts that no message starts with the answer followed by a line break. |
| Round-2 finding 4 (`limits.validate` change) | Unchanged. Text messages are allowed up to 4,096 characters; templates and interactive messages stay at 1,024 (probed, see below). Listed again for the orchestrator. |
| Diff scope (writer's own changes, computed as HEAD against a merge of rr-16-scheduler and main, tree `eaf0ae2`) | **14 files.** 13 are in the allowed list or are message-count test pins. The 14th is outside the list: `tests/test_rr83_prompt_files.py`, a one-line pin update (note N1). `conversation.py` is the open finding 2. |
| Protected files (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`) | Untouched. |
| Full no-key pytest | **4,332 passed, 0 failed, 0 errors** (152.9 s). Nothing was skipped, so the real-Chrome ui_smoke tests ran and passed. |
| `tests/test_hygiene.py` on its own | 35 passed. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed.** The server was stopped afterwards. |
| New tests against the base code (base+main tree plus the branch's test files) | `test_rr96_fewer_messages.py` fails to import on the base (`MAX_TEXT` is missing). The 6 changed existing test files give 14 failed and 51 errors on the base, and all pass on the branch. |
| Adversarial probes (26, run through the engine and the real send path) | **26/26 pass** (details below). |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `9c6f914`). |
| Golden-set count | Not counted. `tests/golden` is not in this checkout (it lives on the unmerged `rr-c02-golden-set` branch). |

### Message count (`scripts/message_count.py`)

| Demo journey (Rohan, 15 steps) | Before (base+main) | After (branch) |
|---|---|---|
| All outbound messages | 10 | 9 |
| Templates (always billed) | 3 (`renewal_first`, `payment_received`, `policy_issued`) | 2 (`renewal_first`, `payment_received_policy_issued`) |
| Session messages | 7 | 7 |
| Answer + card pairs / fitting in one message | 1 / 0 | 1 / 0 |
| Saving, flag off / flag on | – | 1 / 1 |

### Adversarial probes (none committed)

**Combined template, minute boundary** (5 probes): policy issued at +0 s, +60 s or −45 s after payment gives one combined message. At +61 s or +3,600 s, the receipt and the policy go separately.

**Combined template, other cases:**
- The combined text equals the receipt text, a line break, then the policy text, word for word, and is at most 1,024 characters.
- A receipt with an unknown `provider_ref` is sent alone.
- A `policy_issued` message for another policy number is not skipped.

**Splitting long text** (`split_text`):
- Texts of 4,096, 4,097, 9,000 and 12,289 characters give pieces of at most 4,096 characters with every word kept. 4,096 characters stay one message.
- An unbroken 5,000-character token loses no character.

**Cards** (4 card shapes, including a single 2,500-character closing paragraph): every message passes `validate`, only the last message carries the buttons, and every word is kept.

**Merging an answer into a card:**
- `merge_lead` boundary: a merged length of 1,024 merges; 1,025 does not.
- A template never leads a merge.
- An answer held for renewal A is not merged into a card for renewal B; the answer is sent alone and `_waiting` is emptied.
- If the block raises, the answer is not sent and `_waiting` is cleaned up.
- An operator's buttons message is not merged.

**Limits:**
- Text of 4,096 characters is accepted; 4,097 is refused.
- buttons, link_button and template messages of 1,025 characters are all refused.

## Findings

1. **The acceptance criterion is still not met.** The ticket asks for "at least 2 fewer billable messages in the demo journey". The demo journey saves 1 (10 → 9), with `RENEWALS_MERGE_ANSWER_CARD` off or on.
   - The only saving is the combined payment+policy template.
   - The demo's answer+card pair is 1,220 characters, over the 1,024 limit, so the merge never fires.
   - The higher packing threshold saves nothing in the demo.
   - Nothing changed since round 2. **An orchestrator or founder must decide:** either accept a saving of 1 and restate the criterion, or approve a demo wording or flow change (founder sign-off on the demo-script steps).
2. **A do-not-touch file is still edited without approval: `app/engine/conversation.py`** (+13/−3 in `_after_the_assistant`, plus `import contextlib`).
   - The hook sits behind `RENEWALS_MERGE_ANSWER_CARD`, which is off by default, and it is well tested.
   - The orchestrator must either approve it as an additive hook, or have it removed and drop "answer + card in one message" from RR-96 (removing it leaves `send.lead_with` / `cards.merge_lead` as dead code).
   - Also undecided: `RENEWALS_MERGE_ANSWER_CARD` is read straight from `os.environ` and is not in `app/config.py` or the docs. When the flag is on, the module-global `_waiting` dict (keyed by `id(conn)`) is live code. The probes show it is cleaned up on every path tried.
   - Related, minor: `app/engine/send.py` imports the private `_document_link` from `conversation.py`.

### Notes (not blocking on their own)

- **N1. `tests/test_rr83_prompt_files.py` is outside the writer's list** (`22c7e72`, one line). The pinned `GOLDEN_HISTORY_KEY` changed because RR-15 added a `sort` argument to `compare_quotes`.
  - This is needed to integrate rr-16-scheduler with main: on the base+main tree without the change, `test_history_key_unchanged` fails. It is not an RR-96 behaviour change.
  - It belongs to whoever merges rr-16-scheduler (RR-15) into main. The orchestrator should make sure that branch carries the same pin update, or accept it here.
- **N2. `limits.validate` is a behaviour change**, not just a new constant (round-2 finding 4, accepted in round 1). It is unchanged and probed correct.

## Doc lines for the orchestrator to add

- docs/KNOWN_ISSUES.md (orchestrator only): "RR-96: demo journey saves 1 billable message (combined payment+policy template); the answer+card merge is behind RENEWALS_MERGE_ANSWER_CARD (off) and does not fire in the demo (1,220 > 1,024 characters). Acceptance criterion '≥2 fewer' pending orchestrator/founder decision."
- If the flag is kept: document `RENEWALS_MERGE_ANSWER_CARD` (default off; 1/true/yes/on enables it) wherever environment variables are listed.
