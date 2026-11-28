# Answer library and bounds on free model text (RR-78, P-08 part 2)

Status: **every answer is a draft, pending compliance review.** Nothing in the library is approved, and nothing in
the product, the console, the audit log or this document may describe an answer as approved until the compliance
team has reviewed it. Part 1 of RR-78 (transcript export and the weekly verification sample) is a separate branch.

## What it is

The answer library holds one answer for each common question an owner asks in the renewal chat:

| Topic | Id | The question |
| --- | --- | --- |
| `identity` | `AA-IDENTITY` | Who is writing? Is this a scam? Can I trust this message? |
| `commission` | `AA-COMMISSION` | Do you get commission? Does it change what I see? |
| `lapse` | `AA-LAPSE` | What does a lapse mean? What happens if my policy lapses? |
| `ncb` | `AA-NCB` | How does the No Claim Bonus work? What is mine? |
| `idv` | `AA-IDV` | What is the IDV? What is mine? |
| `zero_dep` | `AA-ZERO_DEP` | What does zero dep cover? |
| `cashless` | `AA-CASHLESS` | What does cashless mean? |
| `claims_handler` | `AA-CLAIMS_HANDLER` | Who handles and settles a claim? How do I make one? |
| `opt_out` | `AA-OPT_OUT` | How do I stop these messages? |
| `grievance` | `AA-GRIEVANCE` | Where do I complain? |

Each answer is a versioned JSON file in `app/data/approved_answers/` with English and Roman-script Hinglish wording.
The `approver` field holds the placeholder `pending compliance review`, never a person's name, and `approved_on` is
empty. `app/ai/approved.py` refuses to load a file whose status is not `draft`, whose approver is anything but the
placeholder, or whose `approved_on` is set: marking an answer approved is a deliberate code change after the review,
not a data edit.

**Definitions are the knowledge notes.** For a term the knowledge base defines (lapse, NCB, IDV, zero dep, cashless),
the answer starts with that term's reviewed note in `app/data/kb`, word for word, and its file holds only the
sentences it adds. This follows the RR-93 decision: one text per term to review, never a second copy. The file
stores the note's digest (`kb_note.sha256`) with the answer's version, so when a note changes the loader refuses the
answer until it has been reviewed again, its version raised and the new digest stored (`approved.kb_digest(term)`).

**Figures come from tools only.** The wording of an answer holds no figure at all. An answer may add one figure line
that states the owner's own figure by reference (`{{get_renewal.ncb_percent_now}}`), filled by code from the tool
results of the turn exactly as a model draft is (`app/ai/claims.py`), and checked by `grounding.verify`. When the turn's
tool results do not hold that figure, the line is left out and the answer stands on its own. The `figures` list of each
file names the tool fields a free reply on that topic may state.

## Bounds on free model text

When the owner asks one of these questions and the model answers in its own words, `app/ai/bounds.py` decides whether
those words stay inside the topic's bounds. It is a pure function: it reads nothing and writes nothing. A reply is
outside the bounds when it:

* **promises an outcome**: "guaranteed", "will be approved", "never rejected", "100%", "hassle-free", "pakka",
  "pass ho jayega" and similar, in English and Hinglish (this goes further than grounding's banned words);
* **holds a contact detail**: a web address, an email address or a phone number. No answer carries one, so a reply
  that does made it up;
* **makes a claim the topic forbids** (`must_not_say` in the topic's file): "a discount on your whole premium" (NCB),
  "every garage" (cashless), "we settle your claim" (claims), "you are still
  covered during the grace period" (lapse), "you get the full IDV" (IDV), "covers everything" (zero dep), "zero
  commission" (commission), "compensation" (grievance), "I'm a real person" (identity);
* **strays into another library topic** that is not one of the topic's `related_topics` (an NCB answer that also
  pitches zero dep);
* **states a figure the topic does not carry**, or a figure whose value is not the one in this turn's tool results;
* **leaves out a disclosure the topic must make** (`must_say` for the reply's language): that the assistant is
  automated (identity), that the bonus is on own damage (NCB), that the insurer decides claims (claims), and so on;
* is empty or longer than 900 characters.

Outside the bounds, the check **fails closed**: the library's answer for the topic goes out instead of the model's
words. A check that cannot run fails closed too. The reply is read with contractions written out ("we'll make sure"
is read as "we will make sure", "won't" as "will not"), so the patterns see the long form of a short one. That only
helps a pattern that exists: negated promises ("it will not be rejected", "it cannot be turned down", "no chance of
rejection") have their own patterns since the second gate round.

**Fixed topics: the library's wording only** (gate rounds 5 to 8). On every bounded topic no free model text is
kept: **identity / scam, lapse, who handles claims, IDV** (round 5), **grievance, commission** (round 6), **NCB,
cashless** (round 7) and **zero dep** (round 8) (`approved.FIXED`; opt-out is never bounded, see below). Five gate rounds each found a plain rewording of a forbidden claim on the first four (an OTP
request, cover after a lapse, a claim promise, an IDV promise) that the phrase checks missed; the sixth found the same
on grievance (an outcome promise: "they will make it right", "you'll get your money back") and on commission (an
authority claim: "the IRDA caps it"). The grievance and commission answers are routing or disclosure text with no
figure, so a tailored reply gains little; the grievance answer still carries the partner's configured grievance
contact. The seventh found the next forms of the same claims on NCB and cashless ("we are a regulated broker",
"govt-backed", "the insurer will refund you", "you will be compensated"); the cashless answer has no figure and the
NCB answer carries the owner's bonus where the tool results hold it. The eighth found them on zero dep, the last
free topic ("we are licensed", "the insurer repays you", "you will not pay anything for parts", which contradicts the
answer's own "the excess and exclusions still apply"); its answer carries the owner's zero-dep price where the
`explain_term` results hold it. Eight rounds in a row found rewordings on the deny-list topics, so none is left. So on these topics any model reply but the library's own answer is out of bounds
(problem kind `fixed`), and the library answer goes out instead, with the owner's own figure where the turn's tool
results hold it (the lapse answer carries the end date and the bonus window, the IDV answer the insured value, the
NCB answer the bonus, the zero-dep answer its price). The
cost is precision: a question on these topics about the owner's own case gets the library answer and its figure,
not a tailored reply. This is the conservative choice; it can be relaxed per topic once the compliance team has
reviewed the wording and a stronger check exists. The checks below still run on every topic and are logged by kind
with the `fixed` problem; no topic now relies on them alone. They are kept for a topic that is ever relaxed. Only the
library's own answer, given word for word by the model, is inside the bounds. ("what is zero dep?" and "what does
zero dep cover?" are answered by the rules and never reach the model; "how does zero dep work?", "should I take zero
dep?", "does my policy have zero dep?" and "zero dep kaise kaam karta hai?" do, and get the library answer.)

**Structural checks for the high-risk claims** (gate round 4). Phrase lists were reworded around four rounds in a
row, so the riskiest claims are now checked by structure rather than by phrase:

* *Lapse, inverted:* only allowed wording may speak of cover after the end date ("not insured", "no cover", "without
  insurance", "uninsured", "third-party cover", Hinglish "insured nahi hai"). Those spans are taken out of the reply,
  and any word about cover left ("insured", "insurance", "cover...", "protect...", "safe", "valid", "bima") is an
  unapproved claim. The disclosure itself must be one of those negated forms ("no cover gap" does not count). A
  sentence about the bonus must state the window ("within", "window", "andar") and must not say "forever", "always",
  "anyway" or "hamesha".
* *Identity, inverted:* only a negation that directly governs a list of secrets may name one ("I will never ask for
  your card number, PIN or OTP", "OTP nahi maangungi"). That span is taken out, and any secret word left (OTP, PIN,
  CVV, password, passcode, card number, expiry, verification code, digits) is an unapproved claim. A photo, screen
  grab or screenshot of a message, and the digits or code in a message, are blocked as well.
* *Authority, every topic:* a mention of IRDAI or IRDA, "the regulator", "the insurance (regulatory) authority",
  a "watchdog", an authorisation, a government backing ("government-backed / run / owned / scheme / supervision /
  body", "under government") or a licence or registration ("licensed / registered / certified broker, agent,
  intermediary or partner", "registered with", "official partner") is out of bounds, in any position; since gate
  round 7 also "regulated", "govt", "government-certified / recognised / sponsored", "I.R.D.A." and "I R D A" with
  dots or spaces, a "broking / insurance / agency licence", "hold a licence", "state-backed / state-run", a
  "ministry" and "accredited", and since round 8 the bare "licensed / licenced" and "our / a / the licence", and
  the Hinglish "sarkar / sarkari"; from the parent branch's own round-7 fix also "registered with / under", a
  "recognised" or "official" broker or intermediary, "I.R.D.A.I." with dots, the Insurance Act, and "RBI / state /
  government / govt / ministry-backed, -owned, -run, -mandated, -controlled"
  ("working for the insurance regulator", "IRDAI-authorised", "an IRDA-registered broker", "this service is
  government-backed"); no library answer names one. This is a list of words: an authority claimed in words it does
  not name gets past (see the known gaps).
* *Rejection, every topic:* a sentence that pairs a word for rejecting (reject, deny, refuse, decline, turn down, say
  no, bounce, Hinglish mana, radd) with a negation (not, never, no, nobody, zero, impossible, nahi, namumkin) is a
  promise, once its conditions ("if the terms are not met") are taken out; each condition clause is read on its own
  as well, so "in case of an accident with no rejection whatsoever" is caught. "A claim can be rejected if the policy
  terms are not met" passes. Approval in other words is a promise too ("sail through", "a formality", "accept every
  claim", Hinglish "pass hi hoga", "zaroor approve hoga").
* *NCB:* a sentence that ties a claim to the bonus must say it resets or drops (reset, zero, lose, reduce, drop) and
  must hold no negation.

`tests/test_rr78_library_corpus.py` holds at least ten rewordings of each forbidden claim (lapse cover and bonus, in
English and Hinglish; requests for a secret; a rejection ruled out, in English and Hinglish; IDV full value and best
in the market; NCB kept after a claim). Each is checked by the bounds, with and without a quotes call, and through
the engine, where it must never reach the owner. Correct replies to the same questions are checked to stay inside.
A new rewording a gate finds goes into the corpus first.

**A best-effort deny-list, not a proof.** The bounds name the common ways a reply leaves its topic. A reply can word a
promise or a claim in a way no pattern names, so the check is a filter in front of grounding (`app/ai/grounding.py`),
which stays the check on figures, wording and language; it never replaces it, and passing it proves nothing. Known
gaps (found by the RR-78 gate, 28 Nov 2026; the cheap cases are covered, these are not):

* a promise or claim in words no pattern lists (a paraphrase of "you will be fine", a new way to say the bonus is
  kept after a claim beyond "will not lose / reduce / touch / affect it", "no effect", "carries over", "claim karne
  par bhi");
* a request for a secret that names none of: a code, an OTP, a one-time password, a passcode, a PIN, a CVV, a card
  expiry, a verification, a forwarded SMS or a screenshot of a message. A sentence naming one of these is blocked
  unless the asking itself is negated ("I will never ask for your OTP", "I do not need your PIN", "OTP nahi
  maangungi"); a reassurance in front of a request ("Don't worry, what's the OTP?") clears nothing. A request in the
  same sentence as a negated ask ("I will not ask again, so what is your OTP?") still gets past;
* a promise of an outcome in words no pattern lists. Covered: guarantees, "will be approved / paid", "sure to be",
  "gets approved", negated rejection in passive and active voice ("will not be rejected", "they cannot refuse it",
  "nobody will turn it down", "won't bounce", "rejection is not possible", "no / zero chance of rejection", Hinglish
  "reject nahi hoga", "mana nahi hoga"), "every rupee", "full value of your car", "always the highest", and since
  gate round 6 the plain outcome promises "always sides with the customer", "make it right", "money back", "paisa
  wapas", "in your favour", "will be resolved / sorted / fixed", and since round 7 "refund", "money returned /
  refunded / repaid", "compensated / compensation", "not pay a rupee", "never spend a paisa", "taken care of", and
  since round 8 "repay / repaid", "reimbursed / fully reimbursed", "not pay / spend anything", "get it all back",
  "out of pocket", Hinglish "kuch nahi dena", "poora paisa". Every bounded topic is fixed, so these gaps no longer
  reach the owner on a library topic; they matter only if a topic is relaxed;
* an authority claimed in words the authority list does not name (a named official body, "the government stands
  behind this", or Hindi words for it other than "sarkar / sarkari");
* an identity question sent with any other sentence ("who is this? I got a message from this number.") is not read
  as the identity topic at all (precision first, step 1 below), so it is not bounded and a request for a secret in
  the model's reply is not stopped by the library; "what happens if I don't renew on time?" is not read as the lapse
  topic either (a follow-up: bound the identity topic whenever any sentence asks it, and add "expire / end date /
  not renew / grace" to the lapse matcher);
* a cross-sell that names no add-on and no topic word (a description of an add-on in other words);
* an email or web address spelled out in a form other than "name at domain dot com" or "domain dot com", and a phone
  number spelled out partly in digits and partly in words, or in Hindi number words;
* a figure written in words ("twenty five percent") is not compared with the allowed figures (grounding rejects it).

**Not for opt-out.** The opt-out answer (`AA-OPT_OUT`) is in the library as a draft for review, but it never bounds
a reply: a model reply to an opt-out question is never checked or replaced, so the consent and opt-out paths stay
untouched, as in RR-93 (orchestrator decision, 28 Nov 2026; `approved.NOT_BOUNDED`). A message that asks about
opt-out together with another topic is not matched to any topic either.

**The partner's grievance contact.** The grievance answer (`AA-GRIEVANCE`, version 2) first offers a person from the
partner, then gives the partner's own grievance contact, then the insurer's grievance process, with the Insurance
Ombudsman as the escalation after it. The contact is a configured partner field, never written in the data:
`Settings.partner_grievance_contact`. `app/config.py` belongs to another branch and has no such field yet (a
follow-up for that branch). Until it has, a real deployment gets **no** contact sentence: the synthetic stand-in
`grievance@example.com` (`approved.DEMO_GRIEVANCE_CONTACT`) is used only in a demo run, one whose partner is still the
demo partner (`config.DEFAULT_PARTNER_NAME`, the name used when `RENEWALS_PARTNER_NAME` is not set). With another
partner name the stand-in is neither sent nor treated as known. An empty value leaves the sentence out; a value that fails `grounding.verify` on its own
(a phone number has no tool result behind it) is left out too, so the answer never carries an unchecked figure. The
bounds treat the configured contact as a known fact: a free reply may give it, and any other email address, web
address or phone number in a reply counts as made up.

## Where it runs, and the switch

Only behind the rules-first router of RR-93 (`app/ai/router.py`), so only with `RENEWALS_RULES_FIRST=on` and the Claude
assistant in use. With the switch off (the default) the router is not in place and nothing in the library runs:
every reply is byte-identical to before. In simulated mode every reply is already rule-written and nothing changes
either way.

With the switch on, a turn the rules answer is unchanged (RR-93). A turn the model answers passes through
`approved.bound`:

1. The message is matched to a topic (`approved.topic_for`) only when every sentence of it asks about that one topic,
   no insurer is named, no figure is typed, the question is not about a quote, an option or a price change, and
   nothing touches a person, consent, opt-out, a break, a change to the policy, the bank or a past claim. The quote
   words are tied to a quote or an option: "quote", "option", "plan", "price card", "which insurer / one / policy",
   "cheapest", "the top one", "the top-ranked one", "best IDV", "compare the quotes", "premium went up"; plain
   "which" or "best" are not ("which garages are cashless?" and "what's the best way to complain?" stay topics). Two
   topics in one message, or a topic plus anything else, is not matched. Precision comes first. The demo-script and
   live-smoke messages are not matched (a test checks this).
2. A reply that asks for a person, a rule-written reply and a turn with a note from a person are never touched.
   **The owner's own case** (now only a label: every topic is fixed, so such a reply is replaced as well; the
   library answer carries the owner's own figure). For a term the knowledge base defines (lapse, NCB, IDV, zero dep,
   cashless), when the
   model called a tool none of the topic's own figures comes from (their quotes, their policy), the question was
   about the owner's own case ("does my policy have zero dep?"). The reply is then checked without the figure check
   only, since it carries the owner's figures (grounding has checked them). The disclosures still apply: a lapse reply
   must still say the car is not insured and an NCB reply that the bonus is on own damage, whatever tool the model
   called (the third gate round found a `get_quotes` call switching them off). Zero dep alone has a shorter list for
   this case (`own_case_must_say`: its name, without "add-on"). A promise, a contact, a forbidden claim or another
   topic still sends the library answer instead (`approved.about_own_case`, `bounds.check(own_case=True)`). Since
   gate round 8 every bounded topic is fixed, so an own-case reply is replaced by the library answer (with the
   owner's figure where the tool results hold it) all the same; the own-case reading only decides which problems
   are logged next to `fixed`.
3. Inside the bounds, the model's reply would go out unchanged; with every topic fixed, only the library's own
   wording is inside, so on a library question the owner always reads the library answer.
4. Outside, the library's answer goes out, labelled `answered_by='simulated'` (rule-written, never the model's). It is
   audited as `reply_blocked` with `reason` "outside the answer library's bounds", the answer's `id`, `version`,
   `status` and `approver`, and the kinds of problem found (never the text). The model's stored history gets a short
   note and the answer, so a later model turn knows what the owner was told.
5. Once a reply is judged out of bounds it is never sent. If the library's wording cannot be built, the fixed safe
   line (`render.safe_fallback`) goes out instead; a failed audit write or history note is logged and the answer still
   goes out.
6. Nothing in the library ever ends a turn: an error before the check leaves the model's reply as it was.

`approved.library_status()` counts the replies checked, kept and replaced, by topic.

## Changing an answer

1. Edit the topic's file: wording, figure lines, figures or bounds. Raise `version` by one. A change to a
   knowledge note in `app/data/kb` also needs this: the answers that start with it are refused until then.
2. Keep `status`, `approver` and `approved_on` as they are.
3. Run `pytest tests/test_rr78_library_*.py`. The tests check that each answer, in both languages, with and without
   its figure, passes `grounding.verify`, is in the right language and passes its own bounds; that every example in
   `asked_as` is read as its topic; and that no file writes a figure by hand.
4. Send the change to the compliance team for review with the answer's id and new version.

## Approval

Marking an answer approved is a reviewed code change: the loader's rule on `status`, `approver` and `approved_on`
in `app/ai/approved.py` changes in the same reviewed change as the answer's file, with the real approver record.
Until then the loader accepts only `draft`, the placeholder `pending compliance review` and an empty `approved_on`.

## Open points for the compliance review

* The wording of every answer, in both languages.
* The grievance answer: the order (a person, the partner's grievance contact, the insurer's grievance process, then
  the Insurance Ombudsman) and the wording; the real partner contact replaces the synthetic stand-in in the settings.
* Compliance to confirm the opt-out wording (it says START brings the messages back; this matches the product's
  consent handling today). The opt-out answer never bounds a reply.
