# Ria Renewals: product and customer-journey draft

Status: draft 1 of 3 (product and journey angle). To be merged with the other two drafts.
Scope: what the vehicle owner sees and does, what the assistant says, and the rules behind it.
Not in this draft: the console layout, the v2.0 adapter contract, architecture. They are named here only where the journey depends on them.

All names, numbers and prices below are synthetic. Prices in sample messages are illustrative; in the product every figure comes from the pricing code and data.

## 1. The one-line product

The owner of a car gets a renewal message on WhatsApp. An assistant shows prices from the broker's insurer panel, explains the differences in plain words, and answers questions. The owner taps to choose, pays through a link, and gets the policy in the same chat. The broker's team watches every step and can step in.

The demo has one job: win a paid 90-day pilot. The prospect asked one question: how does this lower turnaround time (TAT)? So every step is timestamped, and the journey is built to finish in one sitting.

## 2. Users

| User | What they want | What the product gives them |
|---|---|---|
| **Vehicle owner** | Renew without a phone call, understand what they are paying for, not be pushed. | A chat that shows prices, explains them, and issues the policy. A person on request. |
| **Renewal operations person** (broker's team) | Fewer manual follow-ups, a faster renewal, no surprises. | The renewal book, the funnel, conversations that need a person, a takeover button, an audit trail. |
| **MISP dealer** | Credit for the renewal of a customer they sold the car to. | Never talks to the assistant. Every renewal record carries their dealer code; the issued policy goes back to v2.0 with that code. The owner sees the dealer's name in the first and last message. |

Lead characters in the demo:

- **Rohan Mehta**, Tata Nexon, DL3CAB1234, Delhi. Policy ends in 30 days. No claim. Writes English. The main path.
- **Ananya Deshpande**, Tata Harrier, MH12AB1234, Pune. One claim this year. Writes Hinglish. The questions path.
- Supporting cast (suggested, obviously synthetic): **Kabir Sample** (Tata Punch, policy lapsed 12 days ago), **Arjun Demo** (Land Rover Defender, high value, asks for a call), **Meera Example** (Range Rover Evoque, already renewed elsewhere), **Farah Testcase** (sold the car), **Dev Placeholder** (payment fails, then succeeds).

Phones follow a fake pattern (+91 90000 00001 onwards), emails are on example.com, policy numbers start with DEMO.

## 3. Rules that hold at every step

1. **Rules decide, the assistant explains.** Every price, date, percentage and count in a message comes from a tool result. If a tool returned no figure, the assistant states none.
2. **Taps change things, words do not.** Confirming details, choosing an insurer, and asking for the payment link each need a tap. Typing "I have paid" changes nothing. The only typed words that act on their own are STOP and a request for a person.
3. **Information, not advice.** The assistant compares; it does not say "buy this one".
4. **Honest about what it is.** It says it is an automated assistant. It says what is simulated in the demo.
5. **The owner can stop or reach a person at any time.**

## 4. Before the first message (checked in code)

A reminder is sent only if all of these are true:

- The renewal record came from v2.0 (mock adapter in the demo) with a phone number and a recorded consent to be contacted on WhatsApp (who, when, how).
- The owner has not opted out.
- The policy is not already marked renewed.
- It is not quiet hours.
- The reminder cap for this policy is not used up.

If consent is missing, the record shows in the console as "No consent, not contacted". Nothing is sent.

## 5. Reminder timing

Days are counted from the policy end date (day 0). The schedule is configuration, not code.

| When | Purpose | Tone |
|---|---|---|
| 30 days before | First reminder. Offer to show prices. | Calm. |
| 15 days before | Second reminder, if no reply. | Calm. |
| 7 days before | Adds one fact: what a lapse means. | Factual. |
| 1 day before | "Ends tomorrow at midnight." | Factual. |
| Day 0 | "Ends today at midnight." | Factual. |
| 3 days after | Lapsed. The car is not covered. Offer to restart. | Factual, no blame. |
| 30 days after | Lapsed. Days left to keep the No Claim Bonus. | Factual. |
| 80 days after | Last message. Bonus is lost after day 90. | Factual. Then silence. |

Rules:

- A reply stops the schedule. If the owner starts and then goes quiet, one "continue where you left off" nudge after 24 hours, then back to the schedule.
- "Remind me later" lets the owner pick: tomorrow, in 3 days, or a week before the end date.
- At most 8 business-started messages per policy. The cap is configurable.
- No urgency that is not a fact. "Ends on 25 Dec" is fine. "Only today" is allowed only when a price hold really ends today.
- The demo needs a control (in the console) to trigger the next reminder now, since nobody will wait 15 days on a call.

Real WhatsApp, to confirm with Meta's current documentation: a message sent outside the 24-hour window after the owner's last message must be a pre-approved template; Meta decides whether a renewal reminder counts as "utility" or "marketing", and a template that mixes the two is treated as marketing; the two are priced differently in India. Free-form replies inside the window are allowed. The demo should mark each outbound message as "template" or "session" so the pilot costing is visible.

## 6. The main journey, message by message (Rohan, English)

The simulator must respect real WhatsApp limits so the demo promises nothing the channel cannot do: at most 3 reply buttons per message, a list of at most 10 rows, body text up to 1,024 characters (checked against Meta's documentation); button title of 20 characters and row title of 24 (to confirm).

**Message 1. First reminder (template, 30 days before).**

> Hi Rohan, this is Ria, the automated renewal assistant of Demo Motors Insurance Broking.
> The insurance on your Tata Nexon (DL3C••1234) ends on 25 Dec 2026, in 30 days.
> I can show you renewal prices from 11 insurers and help you compare. It takes about 5 minutes.
> You bought this policy through Demo Motors, Dwarka.
> Reply STOP at any time to stop these messages.

Buttons: **See renewal options** · **Remind me later** · **Not my car**

The registration is partly masked until the owner engages, in case the number has changed hands.

**Message 2. Check the record.** (Owner tapped "See renewal options".)

> Thanks, Rohan. Please check what I have on record:
> • Car: Tata Nexon 1.2 petrol, 2023, DL3CAB1234
> • Current policy: HDFC ERGO, comprehensive, with zero depreciation and roadside assistance
> • Ends: 25 Dec 2026
> • Claims this policy year: none on record
> Is this right?

Buttons: **Yes, correct** · **I had a claim** · **Something is wrong**

Quotes are not shown until the owner taps "Yes, correct". "Something is wrong" goes to a person (section 10).

**Message 3. Prices.**

> Because you made no claim, your No Claim Bonus goes up from 25% to 35%. That discount is already in these prices.
> Same cover as today (comprehensive, zero depreciation, roadside assistance, insured value ₹7,80,000), for one year from 26 Dec 2026:
> 1. SBI General: ₹14,210 (lowest premium)
> 2. Bajaj Allianz: ₹14,890 (highest claim settlement ratio among the rest)
> 3. HDFC ERGO: ₹15,260 (your current insurer)
> All prices include GST. I am showing 3 of 11 insurers, picked by a fixed rule: the lowest premium, your current insurer, and the highest claim settlement ratio among the rest. This is information to help you choose, not advice.

Buttons: **Compare these 3** · **See all 11** · **Help me choose**

**Message 4. Comparison in plain words.** (Owner tapped "Compare these 3".)

> The cover is the same in all three. Here is what differs:
> • SBI General: ₹14,210 · claim settlement ratio 97.1% · 38 cashless garages within 10 km of you
> • Bajaj Allianz: ₹14,890 · 98.5% · 41 garages
> • HDFC ERGO: ₹15,260 · 99.5% · 52 garages
> In plain words: SBI General costs ₹1,050 less than HDFC ERGO. HDFC ERGO paid a slightly larger share of its claims last year and has 14 more cashless garages near you.
> Claim settlement ratio is the share of claims an insurer paid in FY 2024-25. It does not tell you how any one claim will go.

List button **Choose or change**, rows: Choose SBI General · Choose Bajaj Allianz · Choose HDFC ERGO · Change add-ons · Change insured value · See all 11 insurers · Talk to a person

**Message 5. Summary before payment.** (Owner tapped "Choose SBI General".)

> You chose SBI General. Please check before I create the payment link:
> • Car: Tata Nexon, DL3CAB1234
> • Cover: comprehensive, zero depreciation, roadside assistance
> • Insured value: ₹7,80,000
> • No Claim Bonus: 35%
> • Policy period: 26 Dec 2026 to 25 Dec 2027
> • Premium: ₹14,210 including GST
> This price is held until 11:59 pm on 27 Nov 2026.

Buttons: **Confirm and pay** · **Change something** · **Talk to a person**

**Message 6. Payment link.**

> Here is your payment link for ₹14,210 to SBI General:
> [link] (demo payment page, no real money moves)
> It works until 11:59 pm on 27 Nov 2026. Your policy is issued as soon as the payment is confirmed.
> I will never ask for your card number, PIN or OTP in this chat.

**Message 7. Payment confirmed.** (Sent only when the payment provider confirms.)

> Payment of ₹14,210 received. Reference DEMO-PAY-1042.

**Message 8. Policy issued.**

> Your policy is issued. SBI General, policy number DEMO-SBI-2026-000123, valid 26 Dec 2026 to 25 Dec 2027. The policy document is attached. (Demo: this is a sample policy, not a real one.)
> Renewed through Demo Motors, Dwarka. Reply here any time if you need help.

Attached: the policy PDF. At this point the renewed policy and its status go back to v2.0 through the adapter, with the dealer code, and the console shows the time from first reminder to issue.

**If the owner types "I have paid" before the provider confirms:**

> I checked with the payment provider and I do not see a payment on this link yet. If money has left your account, it usually confirms within a few minutes. Please do not pay twice. I will message you the moment it is confirmed.

Buttons: **Check again** · **Open payment link** · **Talk to a person**

## 7. Taps versus free text

| Step | Needs a tap | Free text is for |
|---|---|---|
| Start | See renewal options, Remind me later, Not my car | "STOP", questions |
| Check record | Yes, correct / I had a claim / Something is wrong | Describing what is wrong (passed to a person) |
| Prices | Compare, See all, Help me choose | Any question; "show me X insurer"; "third party only" |
| Change cover | Each add-on on or off; insured value from offered steps | Asking what an add-on is |
| Choose | Choose [insurer] | Questions. Typing "I'll take SBI" brings back the Choose button; it does not select. |
| Confirm | Confirm and pay | Questions |
| Pay | Payment happens on the payment page only | "I have paid" triggers a status check, nothing else |
| Any time | Talk to a person; Stop reminders (offered under "Remind me later") | "call me", "STOP" |

Free text never moves the journey forward on its own. It can only bring up information or the right buttons.

## 8. How the assistant compares, and how it stays fair

**Facts it may use, all from tool results:**

- Premium, including GST, and the difference in rupees between two options.
- Insured value (IDV), with a one-line meaning: the most the insurer pays if the car is stolen or written off.
- Add-ons included, and the price of adding or removing each.
- No Claim Bonus: the percentage, what it saves in rupees, and whether an option includes bonus protection.
- Claim settlement ratio, with its year and its definition.
- Cashless garages near the owner (count within a set distance of the owner's pincode).
- Whether an option is the owner's current insurer.

**Facts it may not use:** the broker's or dealer's commission, opinions about an insurer's service, anything from outside the data, predictions about a future claim.

**Fairness rules, enforced in code:**

1. Options are compared like for like: same cover type, same add-ons, same insured value where the insurer allows it. If one insurer cannot match, the message says so.
2. Default order is premium, low to high.
3. The three shown first are chosen by a fixed, disclosed rule (lowest premium; current insurer; highest claim settlement ratio among the rest). Commission is not an input to order or selection. A test proves it.
4. Labels are computed facts only: "lowest premium", "your current insurer", "most cashless garages near you". The words "best", "recommended" and "top pick" are not used.
5. "See all" always shows the full panel.
6. If an insurer did not return a price, the assistant says "lowest of the insurers that answered", not "lowest".

**"Help me choose"** asks one question: *What matters most to you?* Buttons: **Lowest price** · **Claims record** · **Garages near me**. The answer re-sorts the list and the assistant explains the trade-off for the top two. It still ends with "the choice is yours".

**"Which one should I take?"** gets:

> I can't pick for you, but here is the short version. If price matters most, SBI General is the lowest at ₹14,210. If you want the insurer that paid the largest share of claims last year, that is HDFC ERGO at ₹15,260. The cover is the same in both. Would you like to talk to a person?

## 9. Likely questions and the right response

| Owner says | Right response |
|---|---|
| "Why is it costlier than last year?" | Call the price-change tool. State only its lines. Example: "With HDFC ERGO you paid ₹14,480 last year; this year it is ₹15,260, which is ₹780 more. Zero depreciation costs ₹1,240 more as the car is a year older, and the insurer's own-damage rate is up ₹610. Your higher No Claim Bonus takes off ₹720 and the lower insured value takes off ₹350." Then offer the lowest-priced like-for-like option. If last year's figure is not in the record, say so and do not guess. |
| "Can I keep my current insurer?" | Yes. Show the current insurer's price first and the Choose button. Mention the difference to the lowest price once, without pressing. |
| "What is zero dep?" | Two sentences in plain words, then this owner's own figure: what it adds to this quote. Offer the "without zero dep" price. |
| "I had a claim" | If the record shows the claim: bonus resets as the rules say; show the rupee effect. If the record shows no claim: do not change the price on the owner's word; hand to a person to verify, and say why. If the expiring policy had bonus protection, say the bonus is kept. |
| "Call me" / "I want to talk to someone" | Hand off (section 10). Do not argue or keep selling. |
| "Can you give a discount?" | No. Prices come from the insurers. Offer real levers: remove an add-on, change the insured value within the allowed range, compare insurers. |
| "The dealer / a website quoted less" | Do not dispute. Ask for like-for-like cover, show the lowest panel price, offer a person. |
| "I only want third party" | Show third-party prices. State once, factually, what is no longer covered (damage to the owner's own car, theft). |
| "Is this a scam? Who are you?" | Say who the broker is, which dealer the policy came through, that payment happens only on the payment page, and that the assistant never asks for card details or OTPs. Offer a call. |
| "I'll do it later" | Offer "Remind me later" with the three choices. No pressure line. |
| "Is the link safe?" | Explain where it leads. In the demo, say it is a simulated page. |
| Anything outside motor renewal | Say it is outside what the assistant can do and offer a person. |

**Hinglish exchange (Ananya, Tata Harrier, one claim on record).** The assistant replies in Roman-script Hinglish only because Ananya clearly wrote in it. Buttons follow the language of her last message.

> **Ananya:** premium itna zyada kyun hai is baar? aur zero dep kya hota hai?
>
> **Ria:** Ananya ji, do wajah hain. Pehli: March 2026 mein ek claim hua tha, isliye No Claim Bonus 20% se 0% ho gaya. Sirf is wajah se premium ₹2,960 zyada hai. Doosri: car ek saal purani ho gayi, toh zero dep add-on ₹1,120 mehenga hua.
> Zero dep ka matlab: claim ke time parts ki ghisai (depreciation) ka paisa nahi kata jaata, insurer poora part ka kharcha deta hai. Aapke quote mein zero dep ₹4,380 ka hai.
> Chahein toh main zero dep ke bina price dikha sakti hoon. Faisla aapka hai.

Buttons: **Zero dep ke bina** · **Sab insurers dekhein** · **Kisi se baat karein**

An English message after this ("ok show me all insurers") gets an English reply. Plain English that contains words like "me", "to", "do" or a name must never be read as Hinglish.

## 10. Consent, opt-out, quiet hours, handoff

**Consent.** Taken from the v2.0 record. Shown in the console next to each owner. No consent, no message.

**Opt-out.** "STOP" (any case), "unsubscribe", "stop messages", the Hinglish "band karo" and "mat bhejo", and the Stop reminders button (offered under "Remind me later") all opt the owner out. This is matched in code before the assistant sees the message. One reply is sent:

> Done. You will not get renewal messages from us on WhatsApp. Your policy on DL3CAB1234 still ends on 25 Dec 2026. Reply START if you change your mind.

After that, nothing is sent, not even by a person from the console, unless the owner writes first. The opt-out goes back to v2.0. One exception: if a payment was already confirmed, the policy document is still delivered.

**Quiet hours.** No business-started message between 9 pm and 9 am India time; it is queued for 9 am. Replies to a message the owner just sent are allowed at any hour. Whether the telecom rules on commercial messages apply to WhatsApp is to confirm; we keep the window either way.

**Handoff to a person.** Triggers:

- The owner asks ("call me", "agent", "talk to a person", or the button).
- The record is wrong (name, car, claim history).
- The assistant could not answer the same question twice.
- Anger or a complaint.
- An insurer declines, or a payment stays pending for more than 15 minutes.
- Optional rule: insured value above a set amount (the luxury models), where a call is offered early.

What happens: the assistant says so, pauses, and the conversation appears in the console under "Needs a person" with the reason and a three-line summary.

> I've asked a member of the Demo Motors Insurance Broking team to help. They work 9:30 am to 6:30 pm, Monday to Saturday, and will message or call you on this number. I'll stay quiet until they hand back.

The person replies in the same thread; their messages are marked as from a person. They can hand back to the assistant. The assistant never claims to be a person.

## 11. The lapsed-policy case (Kabir Sample, 12 days after expiry)

> Hi Kabir, this is Ria, the automated renewal assistant of Demo Motors Insurance Broking.
> The insurance on your Tata Punch (UP14••7777) ended on 13 Nov 2026, 12 days ago. Right now the car is not insured. Third-party cover is required by law to drive on the road.
> You can still renew. If you renew within 78 days, you keep your 25% No Claim Bonus.
> Reply STOP at any time to stop these messages.

Buttons: **See renewal options** · **Remind me later** · **Not my car**

Differences from the main journey:

- Cover starts when the new policy is issued. It is never backdated. The summary states the start date.
- The insurer may need a self-inspection before own-damage cover starts. In the demo this is one simulated step: the owner taps **Start inspection**, the console shows "Inspection approved (simulated)", and the journey continues. When inspection is required differs by insurer and by length of lapse: to confirm for the pilot.
- After 90 days the bonus is lost; quotes are priced at 0% and the message says why.
- Tone: no blame, no fear. State the legal fact once.

## 12. Failures and edge cases

| Case | What the owner sees | What the system does |
|---|---|---|
| Payment fails | "The payment did not go through. No money was taken." Button: Try again. | Status "payment failed". No policy. Same link reusable until the price hold ends. |
| Payment pending | "The bank has not confirmed yet. Please do not pay again." | Poll the provider. After 15 minutes, hand to a person. Issue once only. |
| Owner pays twice | Second attempt is refused on the payment page: "already paid". | One policy per renewal, enforced by an idempotency check. |
| Already renewed elsewhere | "Thanks for telling me. I'll stop reminders for this car." Optional: "Which insurer?" (skippable). | Mark "renewed elsewhere (owner said)". Stop reminders. Write status to v2.0. Not counted as a failure in the funnel. |
| Wrong person ("Not my car") | "Sorry for the trouble. I won't message this number about this car again." | No policy details shown. Stop. Flag the record for the operations team as "wrong number". |
| Owner sold the car | "Understood. I'll stop reminders." Mention once that the buyer needs the policy transferred, and offer a person. | Mark "vehicle sold". Stop. Write status to v2.0. |
| Quote expired | "The price I showed was held until [time]. Here are today's prices." State any change in rupees. | Re-price. The old link is dead. New confirmation tap needed. |
| Insurer declines or needs inspection | "[Insurer] cannot issue this policy online." Offer the other options or a person. No blame on the owner. | Status "declined by insurer". If already paid: say the refund is started (simulated), hand to a person. |
| Insurer does not answer | Show the ones that answered; name the ones that did not. | Retry button. Wording rule 6 in section 8. |
| Owner goes silent mid-way | One nudge after 24 hours with a "Continue" button. | Then back to the schedule. |
| Message arrives while a person has taken over | Nothing from the assistant. | Routed to the console. |
| AI unavailable or no key | Same journey; replies carry a "Simulated assistant" label. | Scripted replies; numbers still from tools. |
| Unsupported content (voice note, photo) | "I can read text only for now." Offer a person. | Logged. |
| Abuse or a request the assistant should not answer | Short, polite refusal; offer a person. | Logged. |

Identity and KYC: the insurer's know-your-customer check is mandatory on real policies. In the demo it is one labelled line, "KYC on record (simulated)". How KYC carries over when the owner switches insurer is to confirm.

## 13. Phase-2 teaser (one, small, honest)

After the policy is issued, the closing message carries one extra button: **Report a claim**. Tapping it replies:

> Reporting a claim in this chat is planned for the next phase and is not live in this demo. When it is, I will take the first details and photos and pass them to your insurer. For now, SBI General's claim helpline is 1800-000-0000 (sample number).

Nothing else from phase 2 is shown. No servicing menu, no endorsements.

## 14. Functional requirements

Priority: **P0** needed for the demo call, **P1** should have, **P2** if time allows.

| # | Requirement | Acceptance criteria | Pri |
|---|---|---|---|
| J-1 | Reminders are sent only when consent exists, no opt-out, not renewed, outside quiet hours, under the cap. | For each failed condition, a test shows no message is created and the console shows the reason. | P0 |
| J-2 | The first reminder names the broker (partner name placeholder), says it is an automated assistant, names the car with a masked registration, the end date, the dealer, and how to stop. | Rendered message contains all six items; no real brand name or logo appears. | P0 |
| J-3 | The reminder schedule is configuration; the console can trigger the next reminder now. | Changing the config changes the schedule without a code change; the trigger sends exactly one message. | P0 |
| J-4 | Quotes are not shown until the owner taps "Yes, correct". | Free text "yes that's right" returns the buttons and no quotes. | P0 |
| J-5 | Every figure in an assistant message appears in a tool result from that turn or an earlier one in the conversation. | An automated check over test conversations finds no figure without a source; a model reply with an unsourced figure is blocked and replaced. | P0 |
| J-6 | The panel excludes Acko and shows insurers by name with text only. | Panel test; no image assets for insurers in the repository. | P0 |
| J-7 | The first three options follow the fixed rule and are disclosed; default order is premium ascending; commission is not an input. | Unit test on the selection function; its signature takes no commission field. | P0 |
| J-8 | Comparison uses only the allowed facts and never the words "best", "recommended", "top pick" or "should buy". | Word check on assistant output in tests, both languages. | P0 |
| J-9 | Choosing an insurer and confirming the summary each need a tap. | Typed "I choose SBI General" and "confirm" do not change state; the buttons come back. | P0 |
| J-10 | The summary shows car, cover, insured value, bonus, period, premium with GST, and the price-hold time before a link is created. | Link is created only after the confirm tap; all seven fields present. | P0 |
| J-11 | A policy is issued only after the simulated provider confirms payment, and only once. | "I have paid" leaves state unchanged; a duplicate confirmation creates no second policy. | P0 |
| J-12 | On issue, the owner gets a policy PDF with a DEMO-prefixed number and a "sample" mark, and the renewed policy with the dealer code is written to the v2.0 mock. | PDF attached in chat; adapter output record exists with dealer code and timestamps. | P0 |
| J-13 | Each step is timestamped and the time from first reminder to issue is computed per policy. | Console shows the figure for Rohan's journey after the walkthrough. | P0 |
| J-14 | Opt-out words and the Stop control are matched in code before the model runs; one confirmation is sent; nothing after. | Test for each keyword in mixed case; later sends are refused, including from the console. | P0 |
| J-15 | Handoff triggers pause the assistant and put the conversation in "Needs a person" with a reason and summary; a person can reply and hand back. | "call me" produces the handoff message; the next owner message gets no assistant reply; hand-back restores it. | P0 |
| J-16 | Replies are in English unless the owner's message is clearly Hinglish; language follows each message. | Test set: 30 English messages with Hindi-looking words stay English; 20 Hinglish messages get Hinglish; English after Hinglish returns English. | P0 |
| J-17 | "Why is it costlier than last year" is answered from a price-change tool; with no prior-year figure the assistant says it does not have it. | Lines in the reply sum to the difference; missing-data case gives no figure. | P0 |
| J-18 | A claim the owner mentions but the record does not show never changes the price; it triggers a handoff. | State and premium unchanged after "I had a claim"; handoff created. | P1 |
| J-19 | Payment failed, pending and expired-quote cases behave as in section 12. | One scripted owner per case; expected messages and statuses appear. | P1 |
| J-20 | "Already renewed", "Not my car" and "Sold the car" stop reminders and write a status to the v2.0 mock without showing policy details to a wrong person. | Three tests; "Not my car" reply contains no policy data. | P1 |
| J-21 | The lapsed journey states that the car is uninsured, the days left to keep the bonus (from code), a non-backdated start date, and a simulated inspection step. | Kabir Sample's walkthrough completes; the start date is the issue date. | P1 |
| J-22 | Quiet hours queue business-started messages to 9 am; replies to the owner are not delayed. | Clock-controlled test. | P1 |
| J-23 | The simulator enforces 3 buttons, 10 list rows and the body length limit. | A message over a limit fails a test rather than rendering. | P1 |
| J-24 | Without an API key the full journey runs on the simulated assistant, labelled as such on every reply. | Test suite passes with no key; label visible. | P0 |
| J-25 | Add-ons and insured value can be changed by taps; prices are recomputed by code and the difference is stated. | Remove zero dep: premium changes by the tool's figure; the reply states that figure. | P1 |
| J-26 | One phase-2 teaser: the "Report a claim" button with the honest reply. | Exactly one such control exists; the reply says it is not live. | P2 |
| J-27 | Every outbound message is tagged "template" or "session" and every state change is in the audit trail with actor (owner, assistant, person, system). | Audit trail for Rohan's journey lists each step with actor and time. | P1 |

## 15. To confirm before the pilot

- WhatsApp: template category for renewal reminders, current India per-message prices, the exact opt-in evidence Meta expects, button and row title limits.
- Whether quiet-hour rules for commercial messages apply to WhatsApp.
- Which claim settlement ratio the broker wants shown (by count or by amount, motor only or whole company, which year) and its source.
- Where "cashless garages near you" data comes from for each insurer.
- Break-in inspection rules per insurer; KYC reuse when switching insurer.
- Price-hold period each insurer actually gives on a renewal quote.
- Whether the broker's licence terms allow the assistant to go further than "information, not advice". We assume not.

Sources checked for this draft: Meta's WhatsApp Business Platform documentation on interactive reply buttons, interactive list messages and pricing (developers.facebook.com); insurer and regulator explainers on the break-in period and the 90-day No Claim Bonus rule. Anything not found there is marked "to confirm" above.
