GATE PASSED

# RR-92 history cache: cloud gate, round 2

- Branch judged: `origin/rr-92-history-cache` at `1453fd8` (commits `1348eec`, `df0717c`, `1453fd8`), diff `git diff origin/main...HEAD`.
- Base: merge-base `1edc452`. `origin/main` has since moved to `7f878ad` (PRs #42 and #43, which include an `app/ai/agent.py` change, `_store_cost`).
- Mode: no key (`env -u ANTHROPIC_API_KEY`), scripted fake client only, no network calls to the model.
- **Not run here:** the Claude-mode demo_check and llm_smoke. A separate local step runs them (see "What the live step must measure").

## Results

| # | Check | Result |
|---|---|---|
| 1 | Files outside the allowed list | `tests/test_agent.py`: one line, the exact change round 1 proposed for finding 1 (justified; the orchestrator should confirm it allowed this). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/*`, `app/config.py`, or other `app/ai` files. |
| 2 | Round-1 finding 1 (`test_agent.py` shape test) | FIXED: `tests/test_agent.py` 46/46 pass |
| 3 | Round-1 finding 2 (the process-wide latch on any 400) | FIXED: no latch on unrelated 400s (engine and HTTP); a 400 that names `cache_control` still latches, which is the intended behaviour |
| 4 | Round-1 finding 3 (stored markers push a request past 4) | FIXED: 2 markers in every case tried |
| 5 | Round-1 finding 4 (strip changes the model's `tool_use.input`) | FIXED: input kept byte for byte, both when sent and when stored |
| 6 | Round-1 finding 5 (share formula) | ADDRESSED: `cache_read_share_all = read/(input+read+write)` is in `last_turn` and the log line, numbers only |
| 7 | Full no-key pytest, branch | **3955 passed**, 0 failed, 0 skipped (123 s). The ui_smoke tests passed too; Chrome rendered in this VM |
| 8 | Full no-key pytest, merge result (`git merge-tree` of origin/main + branch) | **4101 passed**, 0 failed (127 s) |
| 9 | `tests/test_hygiene.py` alone | 35 passed |
| 10 | `test_hygiene` + `test_agent` + `test_rr92_history_cache` | 110 passed |
| 11 | Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed**; server stopped |
| 12 | New tests against `origin/main` code | 26 of 29 fail, 3 pass. The 3 that pass are regression guards: warm-up unchanged, and marker never stored ×2. As written, all 29 error on main because the autouse fixture patches `agent._history_cache_refused`, which main lacks; counted with `raising=False` in a scratch copy only |
| 13 | Gate probes against pre-fix commit `df0717c` | 22 of 26 fail, which reproduces findings 2–5. The same probes pass 27/27 on `1453fd8` |
| 14 | Merge readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean, no conflicting files (tree `fc6b45c`) |
| 15 | Claude-mode demo_check, llm_smoke | NOT RUN here (no key). Separate local step |

### Probe detail (engine path through `ClaudeAssistant.reply`, plus the real HTTP path `/api/sim/conversations/{id}/inbound`; both marker modes)

**Finding 2, unrelated 400s.** Four messages, each on renewal A's 2nd turn, followed by more turns on A and then on renewal B:
- `messages.0: stored thinking block is invalid` (the original probe)
- `prompt is too long: 250123 tokens > 200000 maximum`
- `messages.3.content.0.tool_use.input: Extra inputs are not permitted`
- `Invalid signature in thinking block`

Results:
- Marker counts were `[2, 2, 2, 2, 2]` for every message.
- `history_reset` ran once and the latch stayed False.
- A 400 with `body=None` gave the same result.
- Over HTTP: `[2, 2, 2, 2, 2, 2]` across 6 requests and 2 renewals, latch False. Round 1 saw `[1, 1, 1, 1, 1]` here.

**Finding 2, a 400 that names `cache_control`.**
- `messages.1.content.0.cache_control: Extra inputs are not permitted` latches. Counts were `[2, 1, 1]`: one reset, and the turn still got a reply.
- A 400 that names `cache_control` on a request that carried only the system marker does not latch.

**Finding 3, markers already in the stored history.**
- The original 3-marker injection, including a `ttl: 1h` variant, gives 2 markers in both modes: `['.system[0]', '.cache_control']` (automatic) and `['.system[0]', '.messages[6].content[0]']` (blocks).
- No history reset, and the stored row afterwards has no `cache_control`.
- Markers nested inside `tool_result` content: 2 markers.
- Six markers in a two-message history: 2 markers.

**Finding 4, the model's tool input.**
- `{"note": {"cache_control": "x"}}` is the same in the stored row and in the request sent.
- `_save_history` keeps a `cache_control` key inside the input, and text that contains the word, exactly as given.

**Finding 5, the share fields.**
- `cache_read_share=0.9914` and `cache_read_share_all=0.9496` for 78 input, 9000 read and 400 written.
- The log line holds numbers only: neither the owner's words nor the reply appear.

**`prompt.py` / `history_key()`.** The file is byte-identical to origin/main.

## Findings

None blocking. Non-blocking notes for the orchestrator (no fix required to pass):

1. **(Nit) `last_turn["cache_markers"]` can overcount.** `_count_cache_markers` walks into `tool_use.input`, so a tool input with a `cache_control` key is counted. My probe showed `cache_markers=3` where the request held 2 real markers. Only this number is affected; what is sent and stored is correct. It cannot happen while every tool schema is `strict` with `additionalProperties: false`.
2. **(Residual, accepted design) The latch is still process-wide and not visible.** It now trips only on a 400 that names `cache_control`, which is the first of round 1's suggested options. It is still not shown in `assistant_status()` or `/healthz`. Only a warning log line and `cache_markers=1` in `last_turn` reveal it.
3. **(Process) `tests/test_agent.py:140` is outside the writer's file list.** The change is exactly the one-line fix round 1 asked the orchestrator to decide on. Confirm the orchestrator allowed it; nothing else outside scope was touched.

## What the live step must measure (not run here)

- **Run the live step on the merge result, not the bare branch.** main moved after this branch was cut (`1edc452` to `7f878ad`), and that move includes an `agent.py` change (`_store_cost`, RR-100) and a refreshed `docs/llm-smoke.md`.
- **llm_smoke:** PASS on all five results, and `cache_read_tokens / (input + cache_read) >= 60%`. Current main baseline: 275462 / (380462 + 275462) = **42.0%**, from 39 requests.
- **Also report `cache_read_share_all = read / (input + read + write)`.** With top-level caching the first ratio is close to 100% by construction.
- **Total $ must be below the current main `docs/llm-smoke.md` baseline:** 380462 input, 10320 output, 275462 cache read, 7249 cache write tokens.
- **demo_check in Claude mode:** 15/15.
- **1-hour TTL:** report only, as the ticket asks.

## Doc lines the orchestrator may add

- `docs/llm-smoke.md`, after the live run: add a row "cache read share (read/(input+read)) X%, incl. writes (read/(input+read+write)) Y%" next to the token line.
- If finding 2 above is kept as is, add to KNOWN_ISSUES (orchestrator-owned): "A 400 that names cache_control switches the history cache breakpoint off for the process until restart; visible only in the log and in last_turn.cache_markers."
