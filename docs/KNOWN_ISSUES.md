# Known issues

Written at the end of the final integration and rehearsal, 26 November 2026, and brought up to date the same day after three reviews of the finished build (items 16 to 21, and "Fixed after the reviews"). Everything here is open: each item says what it does to the demo and what to do about it. What was found and fixed in the rehearsal and in the reviews is listed at the end, so nobody goes looking for it again.

The rehearsal ran on one Windows 11 machine with Python 3.11, Chrome 158 and the model `claude-haiku-5-5`.

## Not verified

| # | What | Effect on the demo | Workaround |
|---|---|---|---|
| 1 | **Nothing was run on Linux.** The test suite inside the `python:3.11-slim` container, `sh scripts/start.sh --check` inside it, the Docker image build and a container run behind an access code were all not run. Docker Desktop on the build machine stops a few seconds after it starts, with an error about a stale socket file in its own data folder; fixing another program's data was outside this task. | None when the demo is shown from the founder's Windows laptop, which is how it was rehearsed. A Cloud Run address is unproven. | Show it from the laptop. Before anyone relies on the container: on a machine with a working Docker, run `docker build -t ria-renewals .`, then `docker run --rm -p 8080:8080 -e RENEWALS_ACCESS_CODE ria-renewals` and open `/healthz`; and run `python -m pytest -q` and `sh scripts/start.sh --check` inside `python:3.11-slim`. The first push to GitHub also runs the suite on Ubuntu (`.github/workflows/ci.yml`). |
| 2 | One test is skipped on Windows and so has never run in this build: the saved signing secret gets owner-only file permissions (`tests/test_foundation.py`, POSIX only). | None on a laptop. | It runs with item 1. |
| 3 | The start commands for Linux and macOS were not run. | None on Windows. | `python3 run.py --check` on that machine before the call. |
| 4 | The live gate in [llm-smoke.md](llm-smoke.md) was recorded with the final prompt and tools, but before two small checks were added in code (see "Fixed" items 9 and 10). After they were added the Claude path ran live again: one browser walkthrough, three `demo_check.py` runs and `llm_smoke.py --quick`, all clean. The 22-question table itself was not run a third time. | None expected: the two checks cannot change a figure, the language or what a turn may change. | `python scripts/llm_smoke.py` (22 questions, about 40 requests, a few cents) rewrites the record on the final code. |
| 5 | "Five unscripted questions from someone who has not seen the demo" and the recorded run-through are the founder's items in the demo-ready checklist and are still open. Ten unscripted questions were asked by the build team instead (five as each lead owner). | No recording to fall back on if the network fails on the call. | Record one run of [demo-script.md](demo-script.md) before the call. |
| 16 | **The Claude path was not run live after the review fixes** (see "Fixed after the reviews"). The figure check is stricter now: a rupee amount needs a money field, a percentage a percentage field, and a sum or difference is accepted only for amounts that belong together. The 89 drafts captured from the real model still all pass it, and the prompt and the tools were not changed, so stored chat histories stay valid. No live question was asked with the new check. | If the model does arithmetic the check no longer accepts (the difference of two unrelated amounts, say), that draft is retried once and then replaced by the fixed reply, with "Simulated assistant" on the bubble. More replaced answers than in the rehearsal would show as that label at moment 1. | With the key in the environment: `python scripts/llm_smoke.py --quick` before the call, and the full `python scripts/llm_smoke.py` to rewrite the record (it fails if more than 1 draft in 10 is replaced). |
| 17 | The one-press guard on the pay page (a small script that stops a double click sending the form twice) was checked in a Chromium browser: it runs under the page's content security policy with no console error, a second submit of the same form is stopped, the buttons switch off, and each button still sends its own value (**Simulate a failed payment** still fails). A real double click against a slow server was not tried: the local server answers before the second press lands. | None expected. If a second request does arrive, it gets the "Already paid" page, which is tested. | None needed. |

## Behaviour to know about on the call

| # | What | Effect on the demo | Workaround |
|---|---|---|---|
| 6 | **The model's wording changes from run to run.** The figures do not (they are checked against the tool results), but the same question gets a different sentence each time, sometimes a longer one than the 600 characters the prompt asks for. | A long bubble at moment 1 now and then. | Scroll. Do not promise the prospect a particular sentence; point at the figures and at "information, not advice". |
| 7 | Free-text answers took 2 to 7 seconds in the rehearsal (the first question of moment 1 about 5). Taps are instant. If no question has been asked for more than five minutes, the next answer is a second or two slower. | A short wait with the "typing" dots. | Talk over it. The server gets the assistant ready at start, on **Reset demo** and when a reminder is sent, so sending Rohan's reminder at 1:30 covers the questions at 3:00. |
| 8 | When the assistant hands a conversation to a person, the owner gets two messages: the assistant's own sentence saying why, then the standard handoff message with the team's hours. The first often also says a person has been asked, so the two overlap a little. | Slightly repetitive at 7:30. | None needed. The second message is the fixed wording of the specification. |
| 9 | A handoff is listed under **Needs a person** as "Waiting for a person" until someone presses **Take over** or replies. The detail panel reads "Handed to a person: the assistant is silent" from the moment of the handoff, because the assistant stops at once. | None. | Say "the assistant has stopped; now my colleague takes it". |
| 10 | On the split page at 1280 pixels the **Your process today** tile is one scroll down the console, inside the Turnaround time panel. | At 0:00 the founder scrolls down, types, saves and scrolls back. | As written in the demo script. On `/console` alone, or on a wider window, the tile is on the first screen. |
| 11 | The opt-out confirmation and the "messages are stopped" line are always in English, also after a Hinglish "band karo". Every other fixed card follows the owner's language. | None in the script. | By design: it is the one fixed wording of the specification. |
| 12 | The simulated assistant (no key, or after a fall-back) works from patterns. A question in unusual words gets "Sorry, I didn't follow that"; a second miss in a row hands the conversation to a person. "Yes", "confirm" and "ok" are understood and never count as a miss, and so are "Are you a real person?", "Do I need an agent to renew?" and a question about commission. One question the reviews raised is still a miss in this mode: "Is there a customer care number for claims?" (claims are phase 2; the reply offers a person). | Only if the model or the network fails during the call, and then only for off-script questions. | Use the questions in "What to type" in the demo script; they are answered in both modes. |
| 18 | **While a person holds a conversation the buttons are paused.** A tap gets one line ("A member of the team is helping you now, so the buttons are paused. They will reply here.") and nothing moves until **Hand back to the assistant** is pressed. Typed text gets no answer, as before. | If a handoff happens by accident on the call, the phone answers every tap with that line instead of going on. | Press **Hand back to the assistant** on the console (the conversation is under **Needs a person**), then tap again. |
| 19 | **Send reminder is refused once the owner has replied**, with "The owner has replied, so reminders have stopped" on the row, and while a person holds the conversation. A second press within a minute is refused as a double click. | None in the script: Rohan's reminder at 1:30 is sent before he replies. Pressing it again later shows the refusal, which is the rule working. | None needed. |
| 20 | A payment link whose price hold has ended (7 days) cannot be restarted from the chat: every tap says the link has expired and offers a person, and the console has no action to cancel a payment or reopen the prices. Re-pricing after a hold ends is outside the first build (PRD 9.1). | None in an 11-minute demo. | For the pilot the link and its expiry belong to v2.0 (PRD 7.4). In the demo, **Reset demo**. |
| 21 | The figure check works on numbers, not on meaning. It no longer accepts a count as money or as a percentage, but a real figure used for the wrong thing still passes ("your bonus is 99.5%", when 99.5% is a share of claims paid), and so does a plain number with no money words around it that happens to equal a count. On the tool results of a normal first question, fewer than 1 in 100 made-up amounts now pass (it was about 1 in 9). | None seen. The prompt asks for figures exactly as the tools return them. | Click an answer on the console: each figure is shown with the field it was matched to. |
| 13 | The turnaround time of a live run is a stopwatch on a simulated payment and a simulated issue (seven seconds in the script check, a few minutes when presented). | It is not evidence of the pilot's turnaround time. | Say so, in the words of the demo script. |
| 14 | Times move with the clock. Every reset gives the same book, numbers and chats, but the dates are counted from the day of the reset, so a screenshot from yesterday shows other dates than today's screen. | None. | Reset on the day of the call. |
| 15 | A payment made on the live pay page gets a random reference (`DEMO-PAY-` and six letters or digits), so Rohan's receipt differs from one run to the next. The seeded receipts are fixed. | None. | None needed. |

## Functional requirements (PRD section 9, priority P0)

Every P0 requirement is met on Windows. Three have a part that could not be checked because of item 1.

| Requirement | Status | How it was checked |
|---|---|---|
| FR-1, FR-2, FR-3 reminders and the gate | Met | Tests; reminder sent and refused (opted out, snoozed, cap reached) in the rehearsal; refused after a reply and while a person holds the conversation, over HTTP after the reviews |
| FR-7 to FR-13 the journey, pay link, payment, issue, failed payment | Met | Tests; `demo_check.py`; browser walkthrough; Dev Placeholder's failed then successful payment with the 24-hour window closed |
| FR-17, FR-18, FR-19, FR-20, FR-21 the assistant, grounding, wording, price change, language | Met | Tests; the live gate (22 of 22 grounded and in the right language); ten unscripted questions |
| FR-22, FR-23, FR-25 no-key mode, the key, fall-back | Met | Suite passes with no key; logs and `/healthz` searched for the key; scripted-client tests |
| FR-27, FR-28, FR-29 panel, fair order, labels | Met | Tests; cards read in the rehearsal |
| FR-32, FR-33, FR-34 opt-out, handoff, takeover | Met | Tests; walkthrough rows 7:30 and 8:30 |
| FR-35, FR-37 channel interface, template or session | Met | Tests |
| FR-39 to FR-44, FR-46, FR-47 console, funnel, turnaround, detail, audit, Integration tab, reset | Met | Tests; walkthrough; three resets compared (book, numbers and chats identical) |
| FR-49, FR-50 mock adapter, status pushes | Met | Tests; Integration tab in the walkthrough |
| FR-51 one-command start, `/healthz` | Met on Windows. **Linux container not run** (item 1) | `python run.py --check` |
| FR-52 Dockerfile, access code | The refusal to start without a code and the access gate pass their tests. **The image was not built or run** (item 1) | Tests |
| FR-53, FR-54 labels, hygiene | Met | `tests/test_labels.py`, `tests/test_hygiene.py`; every label read on screen |
| FR-55 tests with no key and no network, end-to-end test | Met on Windows. **Linux container not run** (item 1) | 1,366 passed, 1 skipped (after the review fixes) |
| FR-57 to FR-60 strip, baseline tile, stand-in labels, truthful assistant status | Met | Tests; walkthrough |
| FR-61, FR-62, FR-63, FR-64 transactional templates, service facts, browser smoke, saved secret | Met | Tests; `ui_smoke.py --require-browser`; pay link and policy PDF opened after a restart without a reset |
| FR-65 live gate | Met, with the note in item 4 | `llm_smoke.py`, exit 0; [llm-smoke.md](llm-smoke.md) |

The P1 requirements are all built and their tests pass. FR-5, FR-6, FR-15, FR-16, FR-26, FR-30, FR-31, FR-43 (figure highlight) and FR-45 were also exercised by hand in the rehearsal; FR-4, FR-14, FR-24, FR-36 and FR-56 were checked by their tests only. Nothing from PRD section 9.1 was built.

## Fixed in the final rehearsal

1. The first free-text question of a demo took about 14 seconds, most of it loading the client library on the first use. The server now gets the assistant ready in the background at start, on reset and when a reminder is sent.
2. The browser console showed a missing-icon error on every page. The server now answers the icon request with an empty reply.
3. On the split page at 1280 pixels the renewal book was wider than the console and the **Send reminder** button was cut off. The masked mobile number now sits under the owner's name.
4. The figure table behind an assistant answer ran past the edge of the detail panel. Long field names wrap.
5. A handoff nobody had picked up was listed as "With: A person". It now reads "Waiting for a person", and **Take over** is offered only then. A refused reminder reads "Refused: " and the reason.
6. The pay page wrote amounts as "Rs" while the chat wrote "₹". Both now write "₹".
7. Times in the JSON sent to the mock platform carried fractions of a second. They are whole seconds now.
8. The handoff summary ended with two full stops when the reason already had one.
9. The model once showed a field name from its tools in an answer. The wording check now sends such a draft back, like a banned word.
10. The model sometimes wrote "the price card is just below" without asking for the card. The card is now sent whenever an answer says so, and the prompt asks it to say "above" otherwise.
11. The model invented a small thing three times: what a claim is like without a workshop tie-up, a "second highest" ranking, and what is on the price card. The prompt now rules each out, and the lapse question is answered from the knowledge note with the end date and the bonus window.
12. An amount in an answer could be matched to a count with the same value in the console's figure table (3,000 rupees and 3,000 garages). A rupee amount is now matched to a money field first.
13. The simulated assistant read "can you suggest a restaurant" as "which insurer should I take", and did not understand a request for a better price, "what if I let the policy expire", the price without zero depreciation in Hinglish, "why is my bonus zero" in Hinglish, or a payment said to be made elsewhere. All six are answered now.
14. The seeded receipts had a new random reference after every reset, so two resets did not give exactly the same chats. They are fixed now.


## Fixed after the reviews

Three independent reviewers went through the finished build on 26 November 2026 and reported sixteen findings, several of them the same defect seen from two sides. Each was reproduced first, and each fix has a test that fails on the old code. The decisions are recorded in PRD section 20.

1. Typing "yes" and then "confirm" on the summary handed the conversation to a person, and after any handoff the owner's taps were swallowed, so the phone looked frozen. The simulated assistant now answers a go-ahead by naming the button for that step, and it is never a miss. A tap while a person holds the conversation gets one fixed line (item 18).
2. The figure check accepted made-up amounts and percentages: "10% discount" was matched to the count of 10 insurers, "₹4,000 cashback" to a network of 4,000 garages, and about one round amount in three to the difference of two unrelated fields. A figure is now matched only to a field of its own kind, sums and differences only for amounts that belong together, and figures written in words are caught (item 21 says what the check still cannot see).
3. **Send reminder** went through for an owner who had replied, who had a payment link open, or whose conversation a person held, and a double click sent two steps. The gate refuses all four (item 19).
4. A pay link still took a payment after the owner had tapped "Not my car", "I sold the car" or "I already renewed", and a handoff message then contradicted the closure. A pay link now works only while its renewal is waiting for the payment; the page says "This payment link is no longer valid. This renewal is closed. Nothing was charged."
5. A double click on **Pay** showed "Your payment was not recorded" for a payment that went through. The page sends its form once, and a second request gets "Already paid".
6. An insurer could be chosen with a row id that no card had offered, including a third-party quote the assistant had only read out. Only a row the engine offered chooses. The console's quote panel no longer shows such a set as the current prices.
7. After "Not my car", typed text still reached the assistant, which can read the registration, the insurer and the end date. A closed renewal now gets one fixed line and the assistant is not asked.
8. "I want to opt out", "do not message me again" and "remove my number" were not read as an opt-out. They are now, with other everyday forms in English and Hinglish.
9. "Are you a real person?", "Do I need an agent to renew?" and "I do not want to talk to a person" each silenced the assistant, because a bare "agent", "real person" or "customer care" anywhere in a sentence raised a handoff. A request for a person now needs a request.
10. "Show me all insurers" got "Here are the renewal prices from the 10 insurers" above a card with four rows. The reply now says what the card shows and points to **See all 10 insurers**.
11. Eight days after **Confirm and pay**, the fixed line pointed to **See renewal options**, which answered that the link was open. Every tap now says the link has expired and offers a person (item 20 says what is still open).
