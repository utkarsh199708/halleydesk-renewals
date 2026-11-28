# Answer library (RR-78): draft answers for the common questions

One JSON file per common question. Read by `app/ai/approved.py`; the bounds in each file are applied by
`app/ai/bounds.py`. The full description is in `docs/approved-answers.md`.

**Every entry here is a draft, pending compliance review.** `status` is `draft`, `approver` is the placeholder
`pending compliance review` and `approved_on` is `null`. The loader refuses any other value, so an entry cannot be
marked approved, or given a person's name, by editing these files. Never describe these answers as approved.

**Approval is a reviewed code change.** When the compliance team signs an answer off, marking it approved is done
in a reviewed change to `app/ai/approved.py` (the loader's rule on `status`, `approver` and `approved_on`) together
with the answer's file, never by a data edit alone. Until such a change is reviewed and merged, the loader accepts
only `draft`, the placeholder approver and an empty `approved_on`, and refuses every other value.

| File | Question |
| --- | --- |
| `identity.json` | Who is writing? Is this a scam? |
| `commission.json` | Do you get commission? Does it change what I see? |
| `lapse.json` | What does a lapse mean? |
| `ncb.json` | How does the No Claim Bonus work? |
| `idv.json` | What is the IDV, and what is mine? |
| `zero_dep.json` | What does zero dep cover? |
| `cashless.json` | What does cashless mean? |
| `claims_handler.json` | Who handles and settles a claim? |
| `opt_out.json` | How do I stop these messages? (kept for review; never bounds a reply) |
| `grievance.json` | Where do I complain? |

Fields: `id` (`AA-<TOPIC>`), `topic`, `version` (raise it on any change to the wording, the figure lines or the
bounds), `status`, `approver`, `approved_on`, `review_note`, `asked_as` (example questions, English and Hinglish; the
tests check each is read as this topic), `kb_note` (for a term the knowledge base defines: `{term, sha256}` of the
note in `app/data/kb` the answer starts with, word for word; otherwise `null`), `answer` (English and Hinglish: the
answer's own sentences, added after the note; no figure of its own; `{partner}` is filled from the settings), `figure_line` (optional sentences that state the owner's own figure by reference, such as
`{{get_renewal.ncb_percent_now}}`; the first one whose references fill from the turn's tool results is added),
`contact_line` (grievance only, otherwise `null`: the sentence that gives the partner's own grievance contact in
place of `{contact_line}`; the contact itself is the configured partner field, never written here),
`figures` (the tool fields a free reply on this topic may state), and `bounds` (`must_say` per language,
`must_not_say`, `related_topics`; regular expressions run on the lower-cased reply).

The definitions are the notes in `app/data/kb`, one text per term to review (the RR-93 decision): this library
adds sentences after a note and never keeps a second copy of it. When a note changes, the loader refuses the answer
until it is reviewed again, its `version` raised and the new `sha256` stored (`approved.kb_digest(term)`).

**Fixed topics.** Every bounded topic (`identity`, `lapse`, `claims_handler`, `idv`, `grievance`, `commission`, `ncb`,
`cashless` and `zero_dep`; not `opt_out`, which never bounds a reply) takes the library's wording only
(`approved.FIXED`): any model reply on them is replaced by the answer here, with the owner's figure where there is
one. Their wording is therefore what every owner on those questions reads; review it first.

After any change run `pytest tests/test_rr78_library_*.py`.
