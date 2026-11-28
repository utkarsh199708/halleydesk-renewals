# RR-23 follow-ups

RR-23 (the opt-out confirm card and START) changed the engine only. It was told not to edit `app/ai/`, which another change owns. These items are open and need those files.

## `app/ai/simulated.py`: opt-out wordings the simulated assistant should learn

None of these opts an owner out or brings the confirm card. Each is only answered badly in simulated mode: "Sorry, I didn't follow that", and a second miss in a row hands the conversation to a person (`docs/KNOWN_ISSUES.md`, item 12).

- A wish about one thing typed on its own: "don't text me the price". It should be answered (what can and cannot be left out of a message), not missed.
- A question about stopping in words its `ABOUT_STOPPING` pattern does not know: "What does STOP do?", "stop karu kya?", "stop kaise karu", "STOP likhne se kya hoga?", "stop likhu kya?". The right answer is the existing how-to reply.
- A wish to keep the messages in the same kind of words: "I did not ask you to stop", "don't stop", "band mat kro", "stop mat karo". The right answer is the existing how-to reply.
- Done (RR-64): the break intent is gone from the simulated assistant. `consent.wants_a_break` is answered by the engine (`cards.break_reply`), so `render.a_break` and its branch in `simulated.py` were no longer reached, and both were removed. The prompt still tells the model what to say to a break; that line is harmless and no longer used.
- It never sees an unclear message about stopping, a typed "yes" under the confirm card or START: the engine answers those. If it should mention the card or START in its how-to reply ("To start them again later, reply START"), that is a wording change in `render.about_stopping`.
- The count of misses is not reset by a reply the engine sends. A miss, then a break reply from the engine, then a second miss hands over; before RR-23 the break reply reset the count.

## `app/ai/binding.py`: leftovers of the advice check (`docs/KNOWN_ISSUES.md`, item 25)

- The advice check sends back true comparisons that put the attribute first ("On price, SBI General is the better one") and explicit examples. Both passed at commit d823b7c.
- A bare instruction with a reason after a comma still passes the advice check. It should not.
- A Hinglish instruction with a condition is read as a handoff that is done.
- "Need an address change on my policy" is not read as a request in Claude mode.

Do not fix these by loosening the checks: each needs a test that fails first.

## Not run

- `scripts/llm_smoke.py` (FR-65): not run. RR-23 did not change `app/ai/` or the prompt, but a break is now answered in code where the model answered before.
- The confirm card and START have not been walked in a browser. The phone page already draws list messages (the **Remind me later** list), and nothing under `web/` was changed.
