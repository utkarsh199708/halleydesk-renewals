# Consent and opt-out handling (summary)

Summary of PRD sections 4.2 and 4.8 and the code behind them. Whether this meets any consent or messaging rule is
**not confirmed** (see `open-items.md`).

## Consent in

- A renewal arrives from the customer's platform with a phone number and a recorded WhatsApp consent: flag, date,
  source (PRD 4.2; `customer.opt_in_at`, `customer.opt_in_source`). The console shows this record.
- No recorded consent: no reminder is sent, and the book says "No consent, not contacted".
- The pack has not seen what consent text the owner was actually shown. That is outside this code base (item 1).

## The reminder gate (`app/engine/reminders.py`)

A reminder goes only if: consent is recorded; the owner has not opted out; the renewal is not closed; no person holds
the conversation; the owner has not replied; the cap (default 5) is not used up; none went in the last minute; it is
outside quiet hours when quiet hours are set (pilot value 21:00 to 09:00 India time, off by default in the demo); and
the owner has not asked to be reminded later. Each refusal is audited with its reason.

## Opt-out (`app/engine/consent.py`)

- Matched in code before the model sees the message. Only code opts an owner out or in.
- A clear instruction (STOP, "unsubscribe", "opt out", "do not message me", some Hinglish phrases, the Stop reminders
  row) opts out at once. One fixed confirmation is sent.
- A question about stopping, or a wish to keep the messages, never opts out.
- An unclear message gets one card with two choices; only the tap acts.
- A stretch of time that ends ("till Monday") is not an opt-out; a fixed reply explains how to stop for good.
- After opt-out every send is refused in code, including a person's message from the console. Exceptions: the receipt
  and policy document for a payment already confirmed, and one fixed line if the owner writes again.
- The opt-out is pushed to the customer's platform as a status.
- Every reminder carries the line: `Reply STOP at any time to stop these messages.`

## Opt-in again

Only the typed word START restores messages (a tap or a question does not). The consent record is written anew with
the source "owner replied START on WhatsApp", audited, and pushed to the platform.

## Not decided

How quickly an opt-out must take effect, whether a separate record of withdrawal must be kept, whether the existing
STOP wording is enough, and how this interacts with any do-not-disturb registry: items 1 to 3 in `open-items.md`.
