# Ria Renewals

A demo from Halley Desk. A vehicle owner gets a motor-insurance renewal message in a WhatsApp-style chat. An assistant compares insurers in plain words and answers questions. The owner picks one, pays through a link, and the policy arrives in the same chat. An operations console shows the funnel and the turnaround time, and a labelled mock stands in for the customer's own platform.

**The one job of this demo** is to win a paid 90-day pilot. The founder shows it live on a video call. The customer must see an assistant that guides an owner to the right insurer on WhatsApp, and an honest answer to the first question they will ask: how long does a renewal take, from reminder to policy?

**No message, payment or policy in this demo is real.** Every person, car, price and policy number is made up. Nothing leaves your machine except, if you choose to turn it on, the text of the chat sent to the Claude model.

Contents: [What is real and what is simulated](#what-is-real-and-what-is-simulated) · [Start it](#start-it) · [The three pages](#the-three-pages) · [With Claude and without](#running-with-claude-and-without-a-key) · [Settings](#settings) · [Reset](#reset-the-demo) · [Tests](#run-the-tests) · [Checks before a call](#checks-before-a-call) · [Docker and Cloud Run](#docker-and-cloud-run) · [Map of the code](#map-of-the-code) · [Real WhatsApp and the real platform](#how-the-real-whatsapp-channel-and-the-real-platform-plug-in) · [Not in this build](#what-is-not-in-the-first-build) · [Known limits](#known-limits)

Open issues, each with its effect on the demo and a workaround, are in [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md).

Presenting it? Read [docs/demo-script.md](docs/demo-script.md). The full specification is [docs/PRD.md](docs/PRD.md).

## What is real and what is simulated

The product keeps to one rule: a simulated part always carries its label on screen. A simulated part without its label is a defect.

| Part | In the demo | Label on screen |
|---|---|---|
| Conversation logic, tools, rules in code, state machine, audit | Real | None needed |
| AI assistant | Real Claude when a key is set | "Simulated assistant" on every reply that Claude did not write; the header says which assistant answered last and why |
| Pricing, No Claim Bonus, insured value rules | Real code on a sample rate card, **standing in for v2.0's quotes** | "Sample prices" on each quote card; header: "Prices: sample rate card (stand-in for v2.0)" |
| Claims-paid share and garage counts | Sample figures unless a source is loaded | "sample figure" or "Source: <source>, <year>" beside each |
| Cashless at the dealer's workshop | Sample list on the dealer record | "Workshop tie-ups are sample data from the dealer record" |
| WhatsApp channel | A phone frame in the browser; no message leaves the machine | "Simulated channel" on the phone frame |
| v2.0 (the customer's platform) | Mock adapter: reads a file, writes a table | "v2.0 adapter: mock (file)"; "Mock v2.0 adapter. No real system called." and "Proposed, not in this demo" on the Integration tab |
| Payment | Simulated page; no money moves | "Simulated payment. No money moves." |
| Insurer issuance and policy PDF | Simulated, **standing in for v2.0** | Header: "Issuance: simulated (stand-in for v2.0)"; policy numbers start `DEMO`; the PDF says "SAMPLE. NOT A VALID POLICY." |
| KYC | One line | "KYC on record (simulated)" |
| People, vehicles, dealers | Synthetic | Top banner; `example.com` emails; phone numbers starting `+91 00000` |
| Funnel and turnaround time | Computed from real events on synthetic data | "Sample data" beside each chart; seeded rows marked "sample history" |
| "Your process today" | Typed in on the call | "entered by you, not measured" |

**The rate card and the issuer stand in for v2.0.** In a pilot, prices, the payment link and the policy all come from the customer's platform. This product never connects to insurers, never holds money and never issues a policy. The console's Integration tab shows this in an "In the pilot" panel, and [docs/v2-adapter-contract.md](docs/v2-adapter-contract.md) describes it for the technology team.

## Start it

You need Python 3.11 or later. Nothing else: the first run makes a private environment in `.venv` and installs what it needs (this needs the internet, once, and takes a minute or two).

On Windows (PowerShell or Command Prompt):

```
python run.py
```

On Linux or macOS:

```
python3 run.py
```

(`sh scripts/start.sh` and, on Windows, `scripts\start.ps1` do the same thing.)

You should see these lines, then the server runs until you press Ctrl+C:

```
[run] Starting the demo. Open http://127.0.0.1:4300 in your browser. Press Ctrl+C to stop.
Ria Renewals demo: http://127.0.0.1:4300  (assistant: simulated)
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:4300 (Press CTRL+C to quit)
```

Open <http://127.0.0.1:4300>. The first start builds sixty sample renewals; the demo is ready at once.

To check the install without leaving a server running:

```
python run.py --check
```

It starts the demo on a free port, waits for `/healthz` to answer, stops it, and ends with `Check passed: /healthz answered 200 and the server was stopped.`

## The three pages

| Page | What it is |
|---|---|
| `/` | The split page for presenting: the owner's phone on the left, the operations console on the right, the "Demo. Sample data." banner on top. |
| `/phone` | The owner's phone alone: pick an owner, read the chat, tap the buttons, type. |
| `/console` | The operations console alone: this renewal's stopwatch, funnel, turnaround time, people who need help, the renewal book, one renewal in detail, the Integration tab and the audit trail. |

`/healthz` is a plain status page: it says the demo is up and lists the six modes (assistant, channel, prices, payments, issuance, adapter).

## Running with Claude and without a key

**With Claude.** Put your key in your environment before you start the demo. The demo reads it from the environment variable `ANTHROPIC_API_KEY` and from nowhere else. Never put the key in a file in this repository.

PowerShell:

```
$env:ANTHROPIC_API_KEY = "paste-your-key-here"
python run.py
```

Linux or macOS:

```
read -s ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY
python3 run.py
```

With a key, the server gets the assistant ready in the background when it starts, after every **Reset demo** and when a reminder is sent (the log shows a line `assistant warm-up: ...`). Without this the first question of a demo took about fourteen seconds on Windows, most of it spent loading the client library; with it the first answer takes about as long as any other. A warm-up that fails is ignored: the first question then does the work itself.

**Without a key.** Start it the same way with no key. The assistant is then a simulated one that answers from fixed rules and the same price data, so every figure still comes from the pricing code. Every reply it writes carries the label "Simulated assistant", and the console header reads "Simulated (no key)".

**How the header tells you which assistant answered.** It reports what happened on the last reply, not what was configured:

| Header says | Meaning |
|---|---|
| Claude, no replies yet | A key is set and nothing has been asked yet |
| Claude, last reply OK | The last free-text answer was written by Claude |
| Claude, falling back: timeout (3 of 12 replies) | Some answers were replaced by the simulated assistant, and why |
| Simulated (no key) | No key is set |
| Simulated (RENEWALS_LLM=simulated) | You asked for the simulated assistant |

The model never produces a number. Prices, the No Claim Bonus and the insured value come from code and data: the assistant states a figure as a reference to the tool field that holds it, and code writes the value in before the owner sees the reply (PRD 11.6, "Structured claims"). An answer that states a figure that did not come from a tool is thrown away and replaced. The same check sends back an answer that states a real figure for the wrong thing (another insurer's premium, today's bonus as the renewal one), says "the cheapest" or "cashless at your dealer's workshop" of the wrong insurer, uses a banned word, is in the wrong language, or shows the name of a tool or data field. An answer that tells the owner a person has been asked brings one in, whether or not the model asked. When an answer tells the owner the price card is "just below", the card is sent after it, whether or not the model asked for it. Taps and the payment do not depend on the model at all.

## Settings

All settings are environment variables. None is needed to run the demo on your own machine.

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | unset | Presence selects the Claude assistant. Read only from the environment. |
| `RENEWALS_LLM` | `auto` | `auto`, `claude` or `simulated`. |
| `RENEWALS_LLM_MODEL` | `claude-haiku-5-5` | The model. |
| `RENEWALS_LLM_EFFORT` | `low` | Raise to `medium` if the live check asks for it. |
| `RENEWALS_PARTNER_NAME` | `Demo Motors Insurance Broking` | Shown in messages and the console. |
| `RENEWALS_BIND_HOST`, `RENEWALS_PORT` | `127.0.0.1`, `4300` | `PORT` is honoured on Cloud Run. |
| `RENEWALS_PUBLIC_BASE_URL` | derived from the request | Base for pay and document links. With no access code the demo answers only the Host names 127.0.0.1, localhost and [::1], and this address's host (RR-336), and refuses a change posted from another site. |
| `RENEWALS_DB_PATH` | `var/renewals.db` | The database file. |
| `RENEWALS_SECRET` | generated once, saved to `var/secret` | Signing keys are derived from it. |
| `RENEWALS_ACCESS_CODE` | unset | Required when not bound to the local machine. |
| `RENEWALS_PROXY_HOPS` | `1` | RR-159: proxies in front of the app that append to `X-Forwarded-For` (1 for Caddy or Cloud Run; 2 with a load balancer in front of Cloud Run). Ten wrong codes or passwords a minute lock out that client address only. |
| `RENEWALS_QUIET_HOURS` | `off` | For example `21:00-09:00`. The refusal message names this setting. |
| `RENEWALS_REMINDER_CAP` | `5` | Most reminders per renewal. |
| `RENEWALS_NCB_GRACE_DAYS` | `90` | Days after expiry in which the No Claim Bonus is kept (car window; alias of `RENEWALS_NCB_GRACE_DAYS_CAR`). |
| `RENEWALS_NCB_GRACE_DAYS_CAR` | `90` | RR-169: car NCB grace window. Configurable placeholder; confirm against IRDAI text. |
| `RENEWALS_NCB_GRACE_DAYS_TWO_WHEELER` | `120` | RR-169: two-wheeler NCB grace window. Configurable placeholder; confirm against IRDAI text. |
| `RENEWALS_QUOTE_VALID_HOURS` | `168` | Price hold (7 days); also the life of the pay link. |
| `RENEWALS_SHOW_SERVICE_FACTS` | `true` | Claims-paid share and garage counts in comparisons. |
| `RENEWALS_BASELINE_TAT` | unset | Starting text of the "Your process today" tile, for example `6 days`. It can also be typed in on the console. |

The partner name has a neutral default on purpose: set it to the customer's name only for a call that is agreed with them.

Outcome events for the Halley Desk collector are off by default (`HD_EVENTS`). Their settings, what is sent and what was not checked are in [docs/outcome-events.md](docs/outcome-events.md). Renewals made outside Ria come in through the outcome-feed import on the Pilot report tab (a CSV file; provisional columns, synthetic sample in `app/data/outcome_feed_sample.csv`), described there too.

## Reset the demo

Press **Reset demo** on the console, or from a terminal while the server runs.

PowerShell:

```
Invoke-RestMethod -Method Post http://127.0.0.1:4300/api/demo/reset
```

Linux or macOS:

```
curl -X POST http://127.0.0.1:4300/api/demo/reset
```

It empties the database and builds the sixty renewals again, with the twelve named owners' chats made by the real engine. It takes a couple of seconds and answers `{"ok":true,"renewals":60,...}`. Every reset gives the same book, the same numbers and the same chats, word for word; only the times move, because they are counted back from the moment of the reset. Press it before every call: a finished renewal stays finished until you reset.

## Run the tests

The tests need no API key and no network. Install the test tools once, then run them:

```
python run.py --dev --check
.venv/Scripts/python -m pytest -q
```

On Linux or macOS use `.venv/bin/python` in place of `.venv/Scripts/python`. The whole suite is large: about two minutes on a quiet machine, and up to ten under load. When you are working on one part, run one file, for example `.venv/Scripts/python -m pytest -q tests/test_quotes.py`.

## Checks before a call

With the demo running (and reset afterwards, see below):

```
python scripts/pre_call_check.py
```

Buyer-safe gate (RR-191): health under five seconds with the sample book seeded, the access-code page is a single step, `/`, `/phone` and `/console` load with no placeholder copy, the renewal book and phone chats are non-empty, and Needs a person has a seeded handoff. Then it runs the journey check. Use `--skip-journey` for the readiness checks only. On Cloud Run, prefer `python scripts/warmup_ping.py https://YOUR_ADDRESS` from a scheduler to keep the instance warm.

```
python scripts/demo_check.py
```

It walks the main journey over real HTTP as Rohan Mehta: reset, health, reminder, "View policy details", two free-text questions, choose an insurer, confirm, type "I have paid" (nothing may be issued), pay on the simulated page, receipt, policy message and PDF, the six marks on the console, and a refused reminder to an owner who replied STOP. It prints each step with its time, the assistant mode and `Reminder to policy: N min N s`, and exits non-zero at the first step that fails, naming it. `--no-reset` skips the reset; give another address as the first argument, for example `python scripts/demo_check.py http://127.0.0.1:4300`. If the demo asks for an access code, set `RENEWALS_ACCESS_CODE` in your environment first.

```
python scripts/llm_smoke.py --quick
```

Three questions through the real engine and the real model. It needs `ANTHROPIC_API_KEY` in your environment; without it, it says so and stops. The full version (`python scripts/llm_smoke.py`, 22 questions) writes [docs/llm-smoke.md](docs/llm-smoke.md).

```
python scripts/ui_smoke.py http://127.0.0.1:4300
```

Loads the three pages, checks every script, stylesheet and frame answers, and, if Edge, Chrome or Chromium is installed, draws each page headless and checks it. Add `--require-browser` to fail when no browser is found.

Both `demo_check.py` and the reminder it sends change the demo (Rohan's renewal ends issued), so **press Reset demo after the checks and before the call**.

## Docker and Cloud Run

```
docker build -t ria-renewals .
RENEWALS_ACCESS_CODE=your-code docker run --rm -p 127.0.0.1:8080:8080 -e RENEWALS_ACCESS_CODE ria-renewals
```

The access code must be set to a non-empty value and passed into the container (the container will not start without one, because it listens on all addresses). The `-p 127.0.0.1:8080:8080` form publishes only on the loopback address; open <http://127.0.0.1:8080> and type the code. `/healthz` answers 200 without the code. These two commands were run successfully on 28 November 2026 (Debian 13, Docker 26.1.5; `/healthz` returned 200). For Google Cloud Run, which must run exactly one instance, follow [docs/deploy-cloud-run.md](docs/deploy-cloud-run.md): it covers the three secrets, the deploy command and the public address. A Cloud Run address has not been deployed.

## Map of the code

| Path | What is there |
|---|---|
| `run.py`, `scripts/start.ps1`, `scripts/start.sh` | The one-command start (makes `.venv`, installs, starts, or `--check`). |
| `app/main.py`, `app/__main__.py` | The web application and `python -m app`. |
| `app/config.py`, `app/tenancy.py`, `app/runtime.py`, `app/security.py`, `app/clock.py` | Tenant profiles, settings, small saved state, signed links and the access code, the demo's clock. |
| `app/db.py`, `app/models.py`, `app/interfaces.py`, `app/audit.py`, `app/metrics.py`, `app/seed.py` | The database, shared contracts, the audit log, funnel and turnaround queries, and the reset. |
| `app/engine/` | The conversation engine: consent and STOP words, the state machine, the fixed cards for taps, reminders. |
| `app/ai/` | The assistant: Claude with its tools, the references that code fills in for every figure (`claims.py`), the check on figures (`figures.py`, `grounding.py`) and on what they are said to be (`binding.py`), the simulated assistant, the knowledge base. |
| `app/quotes/` | The sample rate card, pricing rules and the fair comparison of insurers. |
| `app/channel/` | The message channel (the simulator today), its WhatsApp limits and the reminder templates. |
| `app/payments/` | The simulated payment provider, the pay page and the payment rules. |
| `app/policy/` | Policy issue and the sample policy PDF. |
| `app/v2/` | The mock adapter to the customer's platform: renewals due in, status and policy out. |
| `app/hd_events/` | Outcome events for the Halley Desk collector (off by default): the contract, the outbox, the background sender and the outcome-feed import of renewals made outside Ria. |
| `app/api/` | The HTTP routes: phone, console, pay page, policy PDF, reset, Integration tab, health. |
| `app/data/` | The sample data: tenant profiles, per-tenant insurer panels, dealers, OEM vehicle catalogues and renewal feeds, the reminder schedule and knowledge base. |
| `web/` | The pages (`index.html`, `phone.html`, `console.html`) with plain CSS and JavaScript; there is no build step. |
| `scripts/` | The checks before a call, the start scripts and the feed generator. |
| `tests/` | The automated tests. |
| `docs/` | The PRD and build plan, the demo script, tenant configuration, deployment, platform and WhatsApp notes, the live model check. |

## How the real WhatsApp channel and the real platform plug in

**WhatsApp.** The engine sends and receives only through the channel interface, so the real WhatsApp Business channel is one more class behind the same call; the engine, cards and tests do not change. What it needs from the customer, and what is still to confirm with the provider, is in [docs/whatsapp-go-live.md](docs/whatsapp-go-live.md).

**The customer's platform (v2.0).** The mock adapter has three calls: renewals due (in), status (out) and renewed policy (out). In a pilot, prices, the payment link and issuance also come from v2.0 through two proposed calls, or through a link into the customer's own renewal journey. Everything the technology team needs is in [docs/v2-adapter-contract.md](docs/v2-adapter-contract.md).

## Tenant configuration

The registry, tenant-specific databases, OEM catalogues, insurer panels and synthetic profiles are described in [docs/multi-tenancy.md](docs/multi-tenancy.md). The `demo` profile remains the default.

The console can also accept the Halley Desk shared sign-in. It is off by default (`HD_SSO=off`); how to switch it on, the role table and what happens to existing users are in [docs/halley-desk-sign-in.md](docs/halley-desk-sign-in.md).

## What is not in the first build

The console now also has CSV downloads of the book and the audit trail (`GET /api/console/renewals.csv`, `/audit.csv`), a bulk reminder to up to 25 ticked rows (`POST /api/console/reminders/bulk`, each row through the same gate), a sortable dealer table, the money-and-timing tiles, and re-pricing the price cards (Choose, Compare, See all) when a 7-day price hold ends (`app/engine/reprice.py`); an expired payment link still goes to a person ([docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) item 20). They are no longer on the list below.

Each of these is another path that can break live, so it is built only after three clean rehearsals:

- The WhatsApp Cloud API mapping (`docs/whatsapp-go-live.md` says what it is).
- A fourth snooze choice (there are three under Remind me later: 3 days, 7 days, a day before it ends).
- "Help me choose" asking a question and re-sorting (there is one fixed card).
- Changing cover by taps for every add-on, or third-party-only (there is one toggle: zero depreciation).
- A retry worker for a reminder the channel refuses (it is written down and shown on the console).

## Known limits

- Every request uses one configured tenant's SQLite file. The `demo` profile keeps `var/renewals.db`; synthetic profiles have separate files under `var/tenants/`. Pin a deployment with `RENEWALS_TENANT_ID`, or have a trusted ingress set `X-Tenant-ID` as described in [docs/multi-tenancy.md](docs/multi-tenancy.md).
- Seeded history is sample data. The turnaround time of a live run is a stopwatch on a simulated payment and issue, so it is **not** evidence of the pilot's turnaround time. Say so on every call.
- The assistant gives information, not advice. It can ask for the standard price card or for a person, and nothing else: it cannot choose, confirm, pay, issue, opt out or change a price.
- Customer data goes to the model provider when Claude is on (conversation text and tool results, processed outside India; mobile numbers are not sent).
- The Docker commands above were run on 28 November 2026 on Linux (Debian 13, Docker 26.1.5): the image built, the container started behind an access code, and `/healthz` answered 200. A Cloud Run address has not been deployed. GitHub Actions has not run, because the account's Actions billing refused the jobs (see [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) item 1).
- The start commands and the test suite were run on Windows and, on 28 November 2026, on Linux: `sh scripts/start.sh --check` passed, and the suite was green inside `python:3.11-slim` (1,975 passed; the five browser-smoke tests skipped, because that image has no browser). On a Linux host that has Chrome installed, the browser half of `scripts/ui_smoke.py` was not green: `chrome --dump-dom` did not finish. The macOS lines have not been run.
- More, each with its effect on the demo and a workaround: [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md).
