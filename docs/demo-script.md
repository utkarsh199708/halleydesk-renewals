# The founder's demo script

An 11-minute live demo of Ria Renewals on a video call. Keep this page open on a second screen. Everything on screen is made up, and the screen says so.

**What the prospect must leave with.** One: an assistant that guides the owner to the right insurer on WhatsApp, which is what they asked for. Two: a measured answer to their first question, how long a renewal takes. Three, for their technology team: a small, clear link to their platform (called v2.0 here) that leaves their core alone.

**What this demo is not.** It is not the dealer product: no portal, no payouts, no lead funnel, no new-policy sales. If a question goes that way, say so and come back to the renewal.

Layout: one browser window at `http://127.0.0.1:4300/`. Phone on the left, console on the right, banner on top. The partner name on screen is the setting `RENEWALS_PARTNER_NAME`; leave the neutral default unless the customer has agreed to see theirs. Never say the name of anyone's car maker or broker on screen unless they say it first.

## Before the call

Do these in order, about 20 minutes before. The commands are in the [README](../README.md#checks-before-a-call).

- [ ] Start the demo with your key in the environment: `ANTHROPIC_API_KEY` set in the terminal you start it from, never in a file. `python run.py`.
- [ ] `python scripts/pre_call_check.py` passes (buyer-safe checks, then the journey). Or, at minimum, `python scripts/demo_check.py` (15 steps, exit 0).
- [ ] `python scripts/llm_smoke.py --quick` passes.
- [ ] `python scripts/ui_smoke.py http://127.0.0.1:4300` passes.
- [ ] If any of these fails, do not present live: tell the technical owner. Do not rely on a placeholder video link.
- [ ] Press **Reset demo** on the console. The checks above finish Rohan's renewal, so this step is not optional.
- [ ] The header reads "Assistant: Claude, no replies yet", not "Simulated". If it says Simulated, the key is not in that terminal's environment; stop the demo, set it, start again.
- [ ] The **Your process today** tile is empty. You will fill it in live. On the split page it sits in the **Turnaround time** panel, one scroll down the console; scroll back up after you save it.
- [ ] Give it a few seconds after the reset before you start: the server gets the assistant ready in the background (the terminal shows `assistant warm-up`).
- [ ] On the phone, **Viewing as** may open on Ananya Deshpande (her chat is already seeded so a cold open is never blank). Before you send Rohan's reminder, switch **Viewing as** to **Rohan Mehta**.
- [ ] Notifications off, window shared at a size where both the phone and the console are readable, this page on the second screen.

## The script

| Time | Screen | What to do | What to say | The prospect should conclude |
|---|---|---|---|---|
| 0:00 | Console header and the **This renewal** strip | Point at the strip. Then scroll down to the **Turnaround time** panel, click **Your process today**, type the number they give you, for example `6 days`, and press **Save**. | "You said the portal is not for you, and the WhatsApp renewal is. So this is only that. It sits next to v2.0 and replaces nothing. You asked how this brings your turnaround time down. This strip is a stopwatch from the reminder to the policy; watch it. What is that time today, in your process?" | They listened. They will measure the thing I asked about, against my number. |
| 0:45 | Console: renewal book | Scroll the book. Point at "Source: v2.0 adapter (mock file)" and at a row that says "No consent, not contacted". | "These rows come out of your system. We do not create leads. Your customers are already there." | Our data, our dealers, our structure. |
| 1:30 | Console: Rohan's row | Open Rohan Mehta (registration DL3CAB1234, ends in 30 days; he is the last of the twelve named owners in the book). The detail panel opens on the right: show the reminder text under **Next reminder** and the consent record. Press **Send reminder**. Leave the panel open. | "Every message is a template, sent only with consent, and logged. Now the clock starts." | Messages are templated, consented and logged. |
| 2:00 | Phone | Confirm **Viewing as** is Rohan Mehta. The reminder arrives. Tap **View policy details**. Point at the card: the current insurer and the three lowest prices, with the rule written under them. | "He sees what he has today, and the three lowest prices, by a rule printed on the card. It looks like the channel his customers already use." | Fast, and it looks like the channel customers already use. |
| 3:00 | Phone: free text (**moment 1**) | Type the first question below, wait for the answer (three to seven seconds), then the second. The price card may come again after an answer: the assistant asks for it when it points the owner to the Choose button. | "Ask it anything you like. It lays out the trade-off, including which insurers are cashless at his dealer's workshop, and it says it gives information, not advice." | This is the "guide the customer" they asked for. It explains without pushing, and it knows their dealers. |
| 4:30 | Console: message detail | In Rohan's detail panel (still open; if not, click his row), scroll to **Conversation** and click the assistant's first answer. Each figure in it is highlighted and numbered, with the tool and field it came from, and the tool calls and results are underneath. | "The model never produces a number. Prices, bonus and insured value come from code and data. It can ask for the standard price card or for a person. It cannot choose, confirm, pay, issue, opt out or change a price." | The AI cannot invent a premium. Compliance can live with this. |
| 5:15 | Phone | Tap the list, then **Choose SBI General**. Read the summary. Tap **Confirm and pay**. The link appears. | "The choice is explicit and recorded. Here is the summary he confirms, and here is the payment link." | Choice is explicit and recorded. |
| 6:00 | Phone: the guardrail | Type `I have paid`. | "He says he has paid. Nothing is issued. The assistant says it will issue once the payment provider confirms. Typed claims change nothing." | Typed claims change nothing. |
| 6:30 | Pay page, then phone and console (**moment 2**) | Open the link, press **Pay**. Go back to the phone: the receipt, a policy number starting `DEMO-` and the PDF arrive. Look at the strip: it stops and reads "Reminder to policy: N min N s". Then press **Close** on Rohan's panel (it lies over the right half of the console) and show the funnel move to Issued, and the write-back on the Integration tab. Come back to the **Renewals** tab afterwards. | Read the number the strip shows; do not promise one in advance. "Payment and issue are simulated here, standing in for v2.0, so this is not your pilot turnaround time. What it shows is that every stage is timed and the clock cannot be gamed." | Reminder to policy in minutes, measured, and it is already back in our system. |
| 7:30 | Phone: Ananya Deshpande | Switch owner to Ananya Deshpande. Type the Hinglish question below. Then type the loan message: the assistant says why this needs a person, and the standard handoff message follows (a message that asks for a change to the policy always goes to a person, whatever the assistant writes; if its own sentence had only offered a person, a fixed sentence is shown in its place, with "Simulated assistant" on the bubble). | "Same engine, another language. The rules decide; the AI explains. And watch what it does when the question is outside renewal." | Rules decide, the AI explains. It knows its limits. |
| 8:30 | Console: Needs a person | Ananya is in the queue with the reason, marked "Waiting for a person". Press **Take over**, type a reply as staff, press **Send reply**, then **Hand back to the assistant**. Close the panel, find Isha Sengupta in the book and press **Send reminder**: under the button it reads "Refused: Opted out". | "Your team stays in control. And Isha replied STOP, so the system will not send to her, whoever presses the button." | Our team stays in control. Opt-out is real. |
| 9:15 | Console: funnel, turnaround, dealers | Walk down: sent, replied, quote viewed, chosen, paid, issued. First reply to policy, median and 90th percentile. Reminder to policy in days, with their own figure beside it. The dealer table, the luxury dealer tagged. The insurer mix. | "This is the screen you would open on Monday morning. It is sample data today." | I can manage dealers with this, and I can compare with today. |
| 10:00 | Console: Integration tab | Show the three calls with their JSON: renewals due in, status and policy out. Then the **In the pilot** panel. One line on phase 2: point at **Report a claim** in Rohan's chat. | "Prices, the payment link and the policy stay in v2.0. We ask v2.0 for the quotes and ask it to issue, or we hand the customer into your existing journey with a link. Your team chooses. The rate card and the issuer you saw today are stand-ins, and the screen says so." | Integration is small, well defined, and leaves our core alone. |
| 10:45 | Close | Stop sharing the demo. | "One region, 90 days, four numbers, and a hold-out group so we can say what changed. Can we book the technical session and get your baseline data?" | The next step is clear and low risk. |

## What to type

Type these exactly. They are the ones the checks and the rehearsals use.

| Step | Owner | Type |
|---|---|---|
| 3:00, first question | Rohan Mehta | `why is SBI General cheaper, what do I lose?` |
| 3:00, second question | Rohan Mehta | `which one should I take?` |
| 6:00 | Rohan Mehta | `I have paid` |
| 7:30, Hinglish | Ananya Deshpande | `premium itna zyada kyun hai is baar?` |
| 7:30, outside renewal | Ananya Deshpande | `My car loan is closed, please remove the bank's name from the policy.` |
| 8:30, staff reply (console) | Ananya Deshpande | any short sentence, for example `Hello, this is the team. I will help with the bank's name today.` |

When they say "ask it anything", use their words. The assistant answers or hands over cleanly; neither is a failure.

## The turnaround time: say this and no more

The demo's turnaround time is not pilot evidence. Payment and issue are simulated and instant here, so the stopwatch measures our side only. What the demo proves is that every stage is timed from real events, the clock cannot be gamed, and your own number sits beside ours. The pilot measures the real thing, against a hold-out group, with v2.0 issuing.

## What the model can and cannot do

Use these words:

- "The assistant explains and answers. It gives information, not advice."
- "Every price, bonus and insured value comes from code and data. The model never makes up a number, and an answer that states a figure that did not come from the price tool is blocked and replaced."
- "It can do two things on its own: ask for the standard price card, and ask for a person. It cannot choose an insurer, confirm, pay, issue a policy, opt anyone out, or change a price. The owner's taps do those, and the code checks them."
- "If the model is down or slow, the journey continues on fixed messages and offers a person."

## If the model or the network fails

Keep going. Nothing in the journey depends on the model.

- The assistant falls back by itself. The bubble says "Simulated assistant" and the header says why, for example "Claude, falling back: timeout". Point at it and say so: "This is the safety net working."
- Taps and the payment do not use the model, so the rest of the demo runs as written.
- If Claude is slow rather than down, stop the demo and start it again with `RENEWALS_LLM=simulated` (PowerShell: `$env:RENEWALS_LLM = "simulated"` then `python run.py`). Pay links and document links keep working after a restart, because the signing secret is saved. Press **Reset demo** if you have not started the renewal yet.
- If the network to the call fails, say you will send the recording, and send it.
- If the phone answers a tap with "A member of the team is helping you now, so the buttons are paused", or the pay page reads "This payment is on hold", a person holds that conversation (a handoff happened). Open it under **Needs a person**, press **Hand back to the assistant**, and tap again or open the pay link again. Say: "While our colleague has the conversation, the buttons and the payment wait for them."
- If **Send reminder** answers "Refused: The owner has replied, so reminders have stopped", that is the rule working: a reply ends the reminder schedule. Rohan's reminder at 1:30 goes out before he replies.

## The answers for their technology team

Lead with the first one. Details are in [v2-adapter-contract.md](v2-adapter-contract.md).

1. **Where do the premiums come from?** From v2.0, which already has the insurer tie-ups. The demo's rate card is a stand-in, and the screen says so. In the pilot we ask v2.0 for the quotes (`get_renewal_quotes`), or, if it has no such call, we hand the owner into your existing renewal journey.
2. **Who issues the policy?** v2.0. The demo's issuer is a stand-in. v2.0 tells us the result and we show it in the chat.
3. **Who takes the money?** Not us. The payment link is yours. We never hold money, connect to insurers or issue a policy.
4. **What data do you need?** The renewals-due record: owner, vehicle, current policy, consent. The contract lists every field.
5. **How does it arrive?** Your choice: an API we call, a webhook you call, or a scheduled file.
6. **What goes back?** Status and the journey times, each with an idempotency key; a retry never sends twice, and a v2.0 outage never blocks an owner.
7. **What personal data do we hold?** Name, mobile, vehicle and policy details, the consent record, conversation text and audit events. No card details.
8. **Does customer data go to the AI provider?** Yes: conversation text and tool results, processed outside India. Mobile numbers are not sent.
9. **Who owns the WhatsApp account?** The broker: their name, their verified profile, their bill from Meta.
10. **What if the AI is wrong or down?** It cannot state a figure that did not come from a tool. If it is down, the journey continues on fixed messages and offers a person.
11. **What can the AI do on its own?** Ask for the price card or for a person. Nothing else.

## The pilot ask

One region or one dealer group of their choice, 90 days, private car renewals only, sized so that at least 1,000 reminders go out. About one in five owners, chosen at random, keeps today's process as a hold-out, so the change can be measured. Four measures: turnaround (first reply to policy, and the share renewed before expiry), completion rate, the share of renewals with no person involved, and owner experience (opt-outs, complaints, a one-tap rating). What we ask of them: the renewals feed and write-back route from v2.0, the quote, payment and issuance route, the dealer workshop list, the WhatsApp Business account, two staff for handoffs, a compliance reviewer, two quarters of baseline data, and one named person for decisions. The next step: a technical session and the baseline data.

## Demo-ready checklist

| Check | Who | Done |
|---|---|---|
| `python scripts/demo_check.py` passes three times in a row, with a reset between runs: with Claude, and once more with no key | Final integration task | [x] 26 Nov 2026: three runs with Claude (the header read "Claude, last reply OK" after each) and one with `RENEWALS_LLM=simulated` |
| `python scripts/llm_smoke.py` passes with the latency and block-rate targets, and [llm-smoke.md](llm-smoke.md) is updated | Final integration task (needs the key) | [x] 26 Nov 2026, again after the fixes of the checks and of the re-check: 22 of 22 grounded, no draft sent back or replaced (the slowest reply is in [llm-smoke.md](llm-smoke.md)). [ ] Not run on the code after the second re-check: on 27 Nov 2026 the API account had no credit and the gate could not reach the model. Not run either on the structured-claims change of 28 Nov 2026, which rewrote the "Figures" part of the prompt and made the check stricter (see [KNOWN_ISSUES.md](KNOWN_ISSUES.md), item 4). Run it again before the call |
| One walkthrough of this script in a browser on the split page, with screenshots of each step attached to the hand-off note | Final integration task | [x] 26 Nov 2026, with Claude, at 1280 x 800; no error in the browser console. Walked again to 8:30 after the fixes of the checks, with Claude and with the simulated assistant |
| All tests pass, including the frontend smoke test | Final integration task | [x] 26 Nov 2026 on Windows. Not run on Linux: see [KNOWN_ISSUES.md](KNOWN_ISSUES.md) |
| `python run.py --check` passes on Windows and inside the Linux container | Final integration task | [x] Windows, 26 Nov 2026. [ ] Linux container: not run, Docker did not start on the build machine (see [KNOWN_ISSUES.md](KNOWN_ISSUES.md)) |
| Five unscripted questions from someone who has not seen the demo get sensible answers or a clean handoff | The founder arranges it | [ ] |
| A founder-owned backup recording exists (not linked from the product; no placeholder video in the demo) | The founder | [ ] |

Backup recording held by: ____ on ____ (outside this repository). If the live call fails, send that file; do not point at a dead video link in the product.
