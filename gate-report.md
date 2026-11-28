GATE FAILED

# Cloud gate: RR-18 direct WhatsApp Cloud channel (`codex/rr-18-whatsapp-cloud`, PR #59), round 2

Gated commit: `eb4c1b6` (merge of PR #71). The diff was judged as `origin/main...HEAD`, with merge base `acd0163`. There are two fix commits on top of the original `ff2ebdc`: `7698c6f` and `c003d7e`. The fix touched files outside the original list (`app/api/demo.py`, `app/engine/send.py`, `app/main.py`, `app/security.py`, `app/seed.py`), so the full no-key suite was run.

Not run here: Claude-mode `demo_check` and `llm_smoke`. This VM has no Anthropic key; a separate local step runs them. Every server and mock in this gate bound 127.0.0.1 on ports 4651, 4652 and 4660, with a temp DB under /tmp and a throwaway access code. All of them were stopped afterwards. No real account, token or Meta host was used.

## Results

| Check | Result |
|---|---|
| Prev #1: access gate blocks webhook | **Fixed.** Live, access code set, cloud mode: GET verify with the right token returns 200 and echoes the challenge. A wrong token returns 403. Signed POSTs reach the route. Unsigned or bad-signature POSTs return 401. `/api/console/summary` without a cookie still returns 401. `/webhooks/whatsapp/` and `/webhooks/whatsappX` still go to the gate (303). In simulated mode both verbs return 404. |
| Prev #2: seeding and demo reset send to Graph | **Partly fixed.** Startup seeding on an empty DB made 0 Graph POSTs (it was 35) and stored 60 renewals and 49 messages through the simulator. `POST /api/demo/reset` returns 409 and makes 0 POSTs. **But** the 60 synthetic owners stay in the cloud-mode DB, and normal actions on them reach Graph. See finding 1. |
| Prev #3: blocking I/O on the loop and in a transaction | **Fixed.** With a 4 s mock, a signed webhook took 4.04 s. Eight `/healthz` calls made during it took 12–21 ms each. Messages are queued inside the transaction and claimed and sent afterwards on an autocommit connection. Four concurrent copies of one webhook gave 1 processed and 3 duplicates. A later retry was a duplicate. One Graph POST, one reply. |
| Prev #4: non-ASCII `hub.verify_token` | **Fixed.** Returns 403. |
| Prev #5: non-ASCII `X-Hub-Signature-256` | **Fixed.** Returns 401. |
| Prev #6: non-list `entry`/`changes`/`messages`/`statuses` | **Fixed** for the reported shapes: an int, a string or a dict in each of the four fields returns 200. 19 adversarial shapes were tried. **One new 500** comes from the same class. See finding 3. |
| Prev #7: over-long text dropped silently | **Fixed** (audited). A 20,000-char text gives an audit row `message_in {"rejected":true,"reason":"unreadable"}`. No reply goes to the owner, which is acceptable for a nit. Each redelivery adds another row (see finding 4). |
| Opt-out and status probes | After a STOP via webhook, only the confirmation and the fixed "Messages are stopped" line went out, which are the allowed exceptions. The status sequence delivered → read → delivered → failed → sent stayed at `read`, never moving backwards. |
| Scope (step 1) | The fix touched `app/api/demo.py`, `app/engine/send.py`, `app/main.py`, `app/security.py`, `app/seed.py` and `app/db.py`. These are outside "Owns", but each one is what a finding required (gate exemption, seed/reset, queue and dispatcher). Justified. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. The 3-line `tests/test_foundation.py` change only adds the new `.env.example` names. |
| Full no-key pytest | **4099 passed**, 0 failed, 0 skipped (111 s, includes ui_smoke). |
| `--noconftest tests/test_hygiene.py` | 35 passed |
| Targeted files (whatsapp_cloud, gate_fixes, channel, enforcement, seed, sim_api, foundation, rr23_opt_out, reminders, phone_reset) | 1278 passed |
| New tests against older code | `tests/test_whatsapp_cloud_gate_fixes.py` on the pre-fix commit `ff2ebdc`: **21 failed, 8 passed** (the 8 are guard or regression tests that also held before). On a `git archive origin/main` copy: collection error, because the module under test is not in that tree. On the branch: all pass. |
| Simulated `demo_check` (port 4651, access code set) | **15/15 passed** |
| `git merge-tree --write-tree origin/main HEAD` | **Conflicts in 6 files** (see finding 2) |

## Findings

1. **High: cloud mode still puts 60 synthetic owners in the live database, and console and demo-phone actions then send real Graph API messages to their numbers (previous #2 was only partly fixed).** Seeding now runs under `simulated_only()`, but `seed_if_empty()` still fills an empty cloud-mode DB with the demo book (`+91 00000 00xxx`, "Sample Owner NN"). The Cloud channel then serves every later action on those rows.

   Reproduced live in cloud mode with a mock Graph API:
   - `POST /api/console/reminders/bulk` for renewals 1–10 sent 3 `template` messages to `910000000129`, `910000000160` and `910000000119`.
   - `POST /api/sim/conversations/5/inbound` (the demo phone) sent a `text` reply to `910000000141`.

   Against a live account these are the same charged template sends and quality-rating damage as before; they now need one operator click rather than none. `/api/sim/.../inbound` also lets anyone with the access code play any owner and trigger real replies to that owner's real number. Startup seeding should be refused in cloud mode, or the synthetic numbers refused by the Cloud channel. The `/api/sim` inbound route should be off in cloud mode. Note: main's own RR-18 (`7e434b2`, "refuse synthetic numbers off the mock") already guards this.

2. **Blocker for merge: the branch conflicts with `origin/main`, which already contains a separate, merged RR-18 implementation.** PR #67 (`690f190`, branch `rr-18-whatsapp-cloud`) is on main. `git merge-tree` reports conflicts in:
   - `app/channel/__init__.py`
   - `app/channel/whatsapp_cloud.py` (add/add)
   - `app/config.py`
   - `app/main.py`
   - `app/security.py`
   - `docs/whatsapp-go-live.md`

   Main has also gained the RR-16 scheduler since the merge base. This branch's queue and dispatcher, and its claim that there is "no background scheduler", were never tested against it. The orchestrator needs to decide whether PR #59 is superseded by #67 or must be rebuilt on top of it. As it stands it cannot merge.

3. **Low: a signed status whose `status` field is a list or dict returns 500.** For example, `{"statuses":[{"id":"a","status":["read"]}]}` hits `new_status not in _STATUS_RANK` at `app/api/whatsapp.py:_apply_status`, which raises `TypeError: unhashable type`. This is the same class as previous #6: only a holder of the app secret can reach it, but a 500 makes Meta retry. Check `isinstance(new_status, str)` first.

4. **Nit: an over-long inbound text is audited again on every redelivery of the same `wamid`.** Three posts of one id gave three `message_in rejected` rows. Harmless while the route answers 200, but the audit entry could be de-duplicated by `provider_message_id`.

## Doc lines for the orchestrator

- `docs/whatsapp-go-live.md`: "In cloud mode the database must start empty or hold real renewals only; the demo seeder and the demo phone (`/api/sim`) are for the simulated channel." This only holds once finding 1 is fixed.
- Report note: Claude-mode `demo_check` and `llm_smoke` were not run in this VM (no key); the separate local step runs them.
