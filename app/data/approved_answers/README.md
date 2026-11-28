# Answer library (RR-78): draft answers for the common questions

One JSON file per common question. Read by `app/ai/approved.py`; the bounds in each file are applied by
`app/ai/bounds.py`. The full description is in `docs/approved-answers.md`.

**Every entry here is a draft, pending compliance review.** `status` is `draft`, `approver` is the placeholder
`pending compliance review` and `approved_on` is `null`. The loader refuses any other value, so an entry cannot be
marked approved, or given a person's name, by editing these files. Never describe these answers as approved.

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
| `opt_out.json` | How do I stop these messages? |
| `grievance.json` | Where do I complain? |

Fields: `id` (`AA-<TOPIC>`), `topic`, `version` (raise it on any change to the wording, the figure lines or the
bounds), `status`, `approver`, `approved_on`, `review_note`, `asked_as` (example questions, English and Hinglish; the
tests check each is read as this topic), `answer` (English and Hinglish; no figure of its own; `{partner}` is filled
from the settings), `figure_line` (optional sentences that state the owner's own figure by reference, such as
`{{get_renewal.ncb_percent_now}}`; the first one whose references fill from the turn's tool results is added),
`figures` (the tool fields a free reply on this topic may state), and `bounds` (`must_say` per language,
`must_not_say`, `related_topics`; regular expressions run on the lower-cased reply).

After any change run `pytest tests/test_rr78_library_*.py`.
