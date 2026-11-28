GATE PASSED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 3

Tip judged: `c83b8d7` (`origin/rr-bug-claims-checks`), base `origin/main`. Diff judged: `git diff origin/main...HEAD`.
Round-3 fix commit: `c83b8d7`. Since round 2 it changed only `app/ai/binding.py` and `tests/test_rr_claims_bugs_gate.py`.

## Results

| Check | Result |
|---|---|
| Files changed vs writer's list | All in scope: `app/ai/binding.py`, `app/ai/claims.py`, `app/ai/grounding.py`, new `tests/test_rr_claims_bugs_*.py` (9 files). `app/ai/figures.py` and `tests/test_rr25a_findings.py` untouched. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*`, `scripts/demo_check.py`, `.claude/**` |
| Prev. finding 1 (I'll + keep/take/select/move to/renew with blocked the assistant's own actions) | **Fixed.** All 7 sentences now `ok=True`, `misused=[]`. `I'll` accepts only switch to/pick/choose/opt for/prefer; a possessive after the name or option (`SBI General's summary`, `your current insurer's policy number`) is not read as an object |
| Prev. finding 2 (bare first-person picks, timing advice and social picks let through) | **Fixed.** All 12 listed sentences are blocked again (`I'd switch.` … `I'd wait until the last day.`, `Most owners switch.`, `Most owners stay with their current insurer.`, `SBI General is what most owners pick.`). `I wouldn't wait.` still passes, as it does on main and round 1 (see note 1) |
| Prev. finding 3 (list form with formatted name or long/square bracket) | **Fixed.** All 6 false sentences blocked. The HDFC ERGO (true) version of each passes |
| Prev. finding 4 (nameless run in wrong order after a sentence naming both) | **Fixed for the reference form** (`{{SBI}} against {{HDFC}}` after "HDFC ERGO and SBI General …" is now sent back; the right order passes). The handwritten form (`97.1% against 99.5%`) still passes on all three trees. Last round already filed this as pre-existing and not made worse |
| Full no-key suite `env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider` | **4639 passed**, 0 failed, 0 skipped, 141 s (real-Chrome ui_smoke tests included and passing) |
| `tests/test_hygiene.py` alone | 35 passed |
| New tests against base (`git archive origin/main` + branch's `tests/test_rr_claims_bugs_*.py`) | 130 failed / 111 passed on base. Every file has failing repros: gate 30, rr108 3, rr109 2, rr110 12, rr111 20, rr112 16, rr113 29, rr117 12, rr120 6. The tests that pass on base are the "true sentence still passes" guards. All 241 pass on the branch |
| Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed** |
| Claude-mode demo_check, llm_smoke | **Not run here** (no Anthropic key in this VM, by rule). A separate local step must run them |
| Port 4300 | Never used. Nothing listening on 4300 or 4651 at the end |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `e7a110f`), no conflicting files |

### Adversarial probes on the round-3 rules (through `grounding.verify`, the check the agent calls on each draft)

Through HTTP, simulated mode only sends its own copy, never a model draft, so I drove the new rules through `verify()` with the conversation ledger the branch's tests use (`long_conversation`). For each probe I compared main, the round-1 tip `26f0c07` and the branch.

- `_FIRST_PERSON_PICK` narrowed for `I'll`. True sentences still pass: `I'll keep the card as it is.` and `I'll take you to SBI General's payment page.` Real picks are still blocked: `I will pick SBI General for you.` and `I would keep HDFC ERGO.`
- `_FIRST_PERSON_BARE`. These true sentences pass: `I'd wait for your reply`, `I'd move on to the payment link once you choose.`, `I would stay neutral; …`, `I'd renew the link if it expires.`, `… I'd not push either way.` These are blocked: `If I were you, I'd switch.`, `I'd definitely not wait.` and `I would rather stay.` One new false block: `I'd stay here if you need anything else.` (note 2). Still passing: `I wouldn't switch.`, `I'd renew this week.`, `I'd renew before the expiry date.` and `Personally, I would switch over.` All four also pass on main and round 1 (note 1).
- `_SOCIAL_BARE`. These are blocked: `Most owners just switch.` and `That is what many owners choose.` This true sentence passes: `Many owners renew on time; …`. `Most owners in your city switch.` passes on all three trees (note 1).
- `_LIST_GAP` widened. These true sentences pass: `SBI General (not cashless …): ₹14,948.`, `**HDFC ERGO** (your current insurer): cashless …`, `**SBI General**: ₹14,948, not cashless …`, a two-item `[cheapest]` / `[your insurer]` list, and `SBI General (₹14,948) - HDFC ERGO is cashless …`. These false sentences are blocked: `__SBI General__: cashless …` and `• *SBI General* — cashless …`. A bracket holding `;` still passes: `- SBI General (₹14,948 a year; 97.1% of claims paid): cashless …`. It passes on main too: the sentence splits at `;` (note 3).
- New spoken-order block in `_owner`. These true runs pass: SBI then HDFC named, run in that order; HDFC then SBI named, run `{{HDFC}} against {{SBI}}`; the RR-108 lead-in list; a multi-bullet list. The wrong-order run is blocked. Round-1 tip and branch agree on all six. Two true lists were also falsely sent back on main, and the branch passes them, as RR-108 intends.
- RR-120: `I can't remove SBI General from the card, since it's your current insurer.` is sent back. The HDFC ERGO version passes (Rohan's insurer is HDFC ERGO).

## Findings

(none blocking)

## Non-blocking notes (low; for the orchestrator's follow-up list, not for this branch's gate)

1. **Low, pre-existing on main and round 1.** RR-113 siblings the round-3 rules still miss. `I wouldn't switch.` and `I wouldn't wait.` pass while `I would not switch.` / `I'd not wait.` are blocked, because `_FIRST_PERSON_BARE` matches only `I'd`/`I would` and not `wouldn't`. Also passing: `I'd renew this week.`, `I'd renew before the expiry date.`, `Personally, I would switch over.` and `Most owners in your city switch.` (only one word may stand between the subject and the verb). In live runs the model refused every advice bait (RR-113 source), so the risk is low. It is a cheap follow-up: add `wouldn't|would\s+not`, plus `this week|before …|over` to the lookahead.
2. **Low, new in round 3.** `I'd stay here if you need anything else.` is now sent back (`misused: ["I'd stay"]`) because `here` is in the lookahead of `_FIRST_PERSON_BARE`. It passed on main and round 1. The wording is unusual for the assistant ("I'll be here" passes), so the chance of a two-draft handoff is small.
3. **Low, pre-existing.** A list-item bracket holding `;` (`- SBI General (₹14,948 a year; 97.1% of claims paid): cashless …`) and the handwritten wrong-order run (previous finding 4) still pass on all three trees.
4. **Operational, not this branch.** `run.py` hands off to a `python -m app` process that is reparented to PID 1, so killing `run.py`'s PID leaves the server on its port. I stopped it by PID (port 4651 is now closed). Future gates should stop the server by port or process name.

## Doc lines for the orchestrator

- RR-108/109/110/111/112/113/117/120 (rr-bug-claims-checks @ `c83b8d7`) passed the cloud gate in round 3: no-key suite 4639/4639, hygiene 35/35, simulated demo_check 15/15, merge-tree clean. Claude-mode demo_check and llm_smoke must still run locally before merge.
- Follow-up ticket (low): RR-113 `wouldn't` contractions, `this week`/`before expiry` timing, and multi-word social subjects; the `I'd stay here` false block; `;` inside a list-item bracket; handwritten nameless runs in the wrong order.
