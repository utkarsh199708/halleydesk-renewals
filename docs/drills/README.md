# Load, failure and security drills (RR-27, T-49)

Five drills that push the product the way a pilot will: a large book through the scheduler, the
model, channel and v2.0 going down, events that arrive twice or out of order, a crash in the middle
of a payment, and an attack on every route. Each drill is a script in `scripts/drills/`; each has a
fast version that runs in the normal test suite (`tests/drills/`, under 10 seconds in all).

The latest report is [reports/2026-11-28-full.md](reports/2026-11-28-full.md) (and the same data as
JSON beside it). It lists every check (setup, action, expected, observed, PASS / FAIL / SKIPPED,
evidence), the table of every route and its access rule, the timings, and the findings with a
severity, a repro and a suggested ticket title.

**The drills change no product code.** A defect they find is written into the report with a repro;
it is not fixed here.

## Run them

```
python scripts/drills/run_all.py              # full: about a minute; writes docs/drills/reports/<date>-full.md and .json
python scripts/drills/run_all.py --fast       # the small versions (what the tests run); no server
python scripts/drills/run_all.py --only load,security --out /some/folder
python scripts/drills/load.py --size 3000     # one drill on its own, printed to the terminal
python -m pytest tests/drills -q              # the fast versions as tests
python scripts/drills/pins.py                 # each pinned check under a model fix of its defect, and one mutation
```

Use the project's environment (`.venv/bin/python` once `python run.py` has made it) and leave
`ANTHROPIC_API_KEY` unset: the drills use the simulated assistant and refuse nothing without a key.

Exit codes of `run_all.py` and of each drill script:

| Code | Meaning |
|---|---|
| 0 | The drills ran. Every FAIL is a known product defect with a listed finding. The defects are the result: they are in the report, not an error. |
| 1 | A drill error: a check failed with no finding. The drill broke, or the product changed in a way nobody has explained yet. Look at it. |
| 2 | A bad argument (`--only` named a drill that does not exist). |

## What they keep to

* **Throwaway everything.** Every drill makes a temporary folder with its own database
  (`RENEWALS_DB_PATH`), a throwaway signing secret and, for the security drill, a throwaway access
  code. All `RENEWALS_*` variables and the API key are removed for the length of a drill and put back
  afterwards, as is the product clock.
* **Local only.** A drill server binds 127.0.0.1 on a port in 4650-4699, never 4300 (the founder's
  demo); `LiveServer` and `raw_http` refuse any other port. No request goes to any other host. The
  v2.0 failures use RR-19's in-process contract stub; the WhatsApp Cloud checks use RR-18's local
  mock server.
* **Synthetic data only.** Made-up owners named `Drill OwnerNNNNN`, phones `+9100000001NN`, emails on
  `example.com`, policy numbers starting `DEMO-`, the sample qualified person of dealer DLR-014. Sample
  premiums are written as `₹<amount>` in the reports. No Halley Desk price, fee or term appears anywhere.
* **The clock is injected.** The product clock (`app.clock`) is held at 25 Nov 2026, 10:00 India
  time, and moved by hand from one schedule day to the next, so the load drill walks a whole schedule
  without waiting. Wall time is measured only to report timings. The live-server checks run on real time.
* **Failures are injected from outside.** A drill replaces one object for the length of a check and
  puts it back: the channel (`app.channel._channel`), the adapter factory (`app.v2.get_adapter`), the
  assistant's SDK client (a scripted fake), or, in a child process that then dies, one function of the
  payment path. The tests check that everything is put back.

## The drills

| Drill | Script | What it does | Checks |
|---|---|---|---|
| 1. Load | `load.py` | 1,200 renewals (plus 200 queued in quiet hours) through the real scheduler tick and send path: about 5,700 reminders; p50/p90 per send, per stop check and per tick; two ticks at once from two connections; the send time against book size | L1-L7 |
| 2. Failures | `failures.py` | The model down (connection error, timeout, 500, 429, no assistant); the channel down (scheduled reminders, a payment, an assistant reply); v2.0 down (the mock adapter raising, and RR-19's real client over its contract stub: outbox, retry, lost answer, the feed) | M1-M5, C1-C4, V1-V6 |
| 3. Idempotency | `idempotency.py` | The same paid event again and at once; two references for one payment; a late failure after the payment; a stale capture; a late retry; a payment after the price hold; a double click on Pay; repeated and out-of-turn taps; STOP three times; WhatsApp Cloud webhook redelivery and delivery statuses out of order (RR-18) | I1-I14 |
| 4. Restart | `restart.py` | A child process dies (`os._exit`) after the payment commit, inside the issue transaction, and after the issue; then a restart, a tick, the provider's retry, the pay page and "I have paid". The full run also kills a real server with SIGKILL between the pay link and the payment | R1a-R3b, R4 |
| 5. Security | `security.py` | Every route without the cookie; forged, tampered, expired and borrowed cookies and tokens; replay; oversize bodies (declared and chunked); malformed JSON on every route that reads a body; path traversal (raw, `%2e`, `%2f`, `%5c`, NUL); a burst of bad requests and the login lockout; safety headers; cookie flags; cross-site posts and a foreign Host with no access code. Prints the table of every route and its access rule. The routes that may answer without the cookie are pinned in the drill (`EXPECTED_OPEN`), not read from the product's `is_open_path`: S1 flags any route the gate treats differently. S6 posts its bad bodies to the pay button of a renewal kept for it (the simulated button defaults to Pay) and reads the other renewals before and after. The cross-site hole is checked in two halves, S11a (a post from another Origin) and S11b (a foreign Host header), so each can close on its own | S1-S10, S11a, S11b |

The fast versions (`--fast`) are the same checks, smaller: 60 renewals instead of 1,200, no
book-size curve (L7), no real-server kill (R4), and the security requests handed straight to the
ASGI app with the path byte for byte instead of over a socket. The full run sends the same security
requests on raw sockets to a real uvicorn server.

## The fast tests and known defects

`tests/drills/` runs each fast drill once per file and asserts the exact status of every check. A
check that shows a known product defect is pinned with `xfail(strict=True, raises=KnownDefect)` and
its finding id:

* the test states the behaviour the product should have;
* it counts as an expected failure only when the check fails **with exactly that finding**; a check
  that breaks in any other way is an ordinary test failure;
* the day the defect is fixed, the check passes, strict mode fails the test, and the marker must be
  removed (and the finding closed in the next report).

Nothing is skipped to get a green suite.

**Each pin is checked against its own defect** (`scripts/drills/pins.py`, run by
`tests/drills/test_drills_pins.py`). For every finding behind a pinned check there is a *model fix*:
the shortest stand-in for the product change the finding asks for, put in place in the test process
only (one function replaced, put back afterwards). The drill runs again with it, in its fast
in-process form, and the pinned check must PASS. So a pinned check cannot be failing for a second,
hidden reason: the day the real fix lands, the check passes and the strict marker has to go. The
model fixes are not proposals for the product code and are never written to it.

| Pinned check | Finding | Model fix (in the test process only) |
|---|---|---|
| C3, R1b, R2b, R3b | F-FAIL-2, F-RESTART-1 | a duplicate paid event is passed to the engine, which finishes the issue and sends any receipt or policy message still owed. R1b, R2b and R3b are no longer pinned (F-RESTART-1 is fixed, RR-333); their rows stay as a check that the model fix and the real fix agree |
| V1b | F-FAIL-3 | the receipt is sent on the "paid but not issued" path |
| S6 | F-SEC-5 | RecursionError is caught where /login and the callback parse a body |

The same module runs three **mutations**: the access gate wrongly lets `/api/console/` through (the
security drill must fail S1); and, one at a time, each half of RR-336's fix for F-SEC-1 is switched off
(`app.local_guard.foreign_host` or `cross_site_change`): that half's check, S11b or S11a, must fail with
F-SEC-1 again and the other must still pass. The tests check all three.

## Findings (2026-11-28)

| Id | Severity | Finding | Suggested ticket title |
|---|---|---|---|
| F-RESTART-1 | high | Fixed by RR-333 (checks R1b, R2b and R3b now pass): a payment committed just before a crash used to be left unfinished, with the provider's retry answered "duplicate", nobody brought in and the chat saying it saw no payment | Done: a retried paid event reaches the engine (still answered "duplicate"), and one start-up pass (`app/engine/payment_resume.py`) finishes every paid-no-policy and issued-never-announced renewal; "I have paid" on a confirmed payment says so and brings in a person |
| F-FAIL-1 | medium | Fixed by RR-334 (check C2 now passes): a transient channel failure at the scheduled time used to drop that day's reminder, and the whole schedule then ran a step late. A passing refusal (the channel raised, the Cloud API not reached, its rate limit) now waits in the queue for a retry, the first within 5 minutes, capped by RENEWALS_SEND_RETRY_MAX_TRIES | Done: retried on a later tick the same day, with a cap; a refusal by rule is still dropped |
| F-FAIL-2 | medium | A receipt or policy message the channel failed to send is never sent again | Keep refused payment_received / policy_issued sends owed and resend them when the channel is back |
| F-FAIL-3 | medium | When the policy cannot be issued after a confirmed payment, the owner gets no receipt | Send the receipt on the "paid but not issued" path, before the hand-off |
| F-SEC-1 | medium | Fixed by RR-336 (checks S11a and S11b now pass): with no access code, another web page in the presenter's browser could post to the demo's no-body routes, and a foreign Host header was answered | Done: with no access code, a Host other than this machine or the public base URL's gets 403, and so does a change from another site (`app/local_guard.py`) |
| F-IDEM-1 | low | Fixed by RR-105 (check I8 now passes): a signed paid event dated after the price hold ended used to be issued at the expired price | Done: the payment is recorded and a person is brought in |
| F-SEC-2 | observation | Ten wrong access codes from one client address lock that address out of /login for a minute | Done in RR-159: counted per client address, so other visitors are not locked out |
| F-SEC-5 | low | A deeply nested JSON body (40 KB) makes POST /login and POST /api/payments/callback answer 500 | Catch RecursionError where a body is parsed by hand; answer 400 |
| F-LOAD-1 | observation | Every send re-reads the whole book for the stop conditions: fine at 1,200, projected past the 60 s tick interval from about 6,000 renewals | Scope the per-send stop checks to the renewal, or run them once per tick |
| F-SEC-3 | observation | Every rejected payment callback writes an audit row; no rate limit | Rate-limit rejected callbacks; fold repeats |
| F-SEC-4 | observation | The payment callback is behind the access gate, so a real provider could not reach it on a hosted demo | Only if a real provider is wired here: open the callback (it has its own signature) |

What held, in short: 1,200 renewals and about 5,700 reminders with no error, no duplicate and no
message to an owner without consent or opted out, the slowest tick about 6 s against a 60 s interval; two
ticks at once never send twice; the model falling back every way it can fail, labelled and audited;
a payment never undone by a failing channel or adapter; every duplicate, concurrent or
out-of-order payment event leaving exactly one payment, one policy and one receipt; a crash never
leaving half a transaction; no route reachable without the access cookie; every forged token
refused; no 5xx from a burst of 600 bad requests; no file reachable by path traversal.

## Limits of the drills

* **Skipped:** V6, the v2.0 price, payment-link and issuance clients, are PR #55, not on main. Prices,
  link and issuance on main are the labelled stand-ins.
* **Phone numbers repeat every 100 renewals** (`+9100000001NN` gives 100 numbers), so the load book
  shares them. That is harmless for the send-only load drill; a future inbound or channel load drill
  keyed by mobile would route wrongly and needs unique numbers, which the synthetic-data rule
  (`+9100000001NN`) does not allow beyond 100. The webhook checks (I13, I14) use one renewal.
* **Timings are wall-clock on whatever machine runs them** (the report names the commit and the
  time). They are reported, not asserted, except that a whole tick must fit inside the 60 s interval.
* **S11a and S11b (cross-site, foreign Host) run in process** in both modes: the server's access code is fixed at start-up,
  and the check needs the gate off. The middleware decides the same way in both.
* **No load through HTTP.** The load drill drives the scheduler and the send path directly; the HTTP
  layer is exercised by the security drill's burst of bad requests (600 in the full run).
