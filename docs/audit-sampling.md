# Transcript export and the weekly verification sample (RR-78 part 1)

Demo. Sample data. This page covers part 1 of RR-78: transcript export and a weekly random sample of
conversations that staff check by hand, the way a distance-marketing compliance team checks recorded
sales calls. Part 2, the approved answer library, comes after RR-93 and is not built yet.

## What it reads and what it never writes

* It only reads. The code is in `app/review/`. It opens the database in SQLite read-only mode
  (`mode=ro`, `PRAGMA query_only`) and runs plain `SELECT`s over `renewals`, `messages`,
  `audit_log`, `payments` and `quote_sets`. It adds no table, column, audit row or setting.
* A worksheet is a pair of files (`.md` for staff, `.json` for tools), written under the review
  folder: `RENEWALS_REVIEW_DIR` when set, otherwise `~/.local/share/ria-renewals/review-worksheets`
  (or `$XDG_DATA_HOME/ria-renewals/review-worksheets`). A folder inside the repository is refused,
  so a transcript can never be committed.

## Masking: what leaves and what does not

| Leaves | Never leaves |
| --- | --- |
| Renewal id, v2.0 id, owner name, dealer code, state, flags | The stored record (`renewals.record`) |
| Mobile number with only the last two digits (`+••••••••••01`) | The assistant's history (`llm_history`), which holds prompt text |
| Message time, direction, kind, who answered, text, option titles | The inputs the assistant gave its tools |
| The figures each tool returned (scalar values, by key) | Tool-result keys that name a prompt, system text, key, token, secret, history or signature |
| | Signed pay links (cut to `/pay/(signed link hidden)`), `t=`/`token=`/`sig=` values, key-shaped strings |

Phone numbers written inside any text (with a `+` country code, or 10 to 13 bare digits) are masked
the same way. Dates, amounts and insured values are left as they are.

CSV is formula-safe: a cell that starts with `=`, `+`, `-`, `@`, a tab, carriage return or newline
(also after leading spaces, and the full-width forms) gets a leading apostrophe. The masked mobile
starts with `+`, so in a CSV it reads `'+••••••••••01`.

## Transcript export

* One renewal: `GET /api/review/transcripts/{renewal_id}?format=json|csv`
* A date range (whole days, India time, both ends included, at most 92 days):
  `GET /api/review/transcripts?from=2026-11-16&to=2026-11-22&format=json|csv`
* Command line: `python scripts/transcript_export.py export --renewal 12 --format csv --out rohan.csv`
  or `... export --from 2026-11-16 --to 2026-11-22 > week.json`.

The JSON carries `scope`, `counts {conversations, messages}`, a note and the conversations. The CSV
has one row per message.

## The weekly verification sample

* **The week** is an ISO week (`2026-W47`: Monday 00:00 to the next Monday 00:00, India time). Left
  out, it is the last complete week before the clock's now. The script takes `--today YYYY-MM-DD`
  to choose that clock; the code takes `now=`.
* **The pool** is every renewal with at least one message in the week.
* **Classes.** Each conversation gets flags, and one class: its first flag in this order.
  1. `opt_out`: an `opted_out` or `opt_out_confirm_offered` audit row in the week, or `opted_out_at` in the week.
  2. `handoff`: a `handoff_raised` or `operator_takeover` audit row in the week, `handoff_at` in the
     week, or a message in the week answered by a person.
  3. `expiry_hold`: the lapsed reminder (`renewal_lapsed`) sent in the week; an unpaid payment link
     that ran out in the week; a price hold that ended in the week while the renewal was still unpaid;
     or the policy end date in the week while the renewal is not paid, issued or closed.
  4. `standard`: none of these.
* **Stratified.** One conversation is drawn from every class the week has, then the rest at random
  from what is left. The default size is 10 (1 to 200). A size smaller than the number of classes
  present is raised so every class is represented, and the worksheet says so.
* **Deterministic.** The draw is seeded with SHA-256 of `seed|week` over pools sorted by renewal id.
  The same seed, week and data give the same sample and byte-identical worksheet files (they carry no
  time of drawing). Pick a fresh seed each week and keep it out of sight of the people whose answers
  are checked, so the sample stays a surprise; write the seed down so the sample can be drawn again.
* **The worksheet** has one section per sampled conversation and one set of boxes per turn: what the
  owner typed or tapped, every answer sent back with who answered (`system`, `simulated`, `model`,
  `operator`), the options and the tool figures shown, then `[ ] correct`, `[ ] wrong`,
  `[ ] needs compliance` and room for notes. Message text is quoted and escaped, so an owner's text
  cannot tick a box or add a heading. An empty week still gets a worksheet that says there was nothing
  to review.

Routes:

* `GET /api/review/counts?week=2026-W47`: counts by class only.
* `GET /api/review/sample?seed=...&week=2026-W47&size=10`: the sample, masked.
* `POST /api/review/worksheets` with `{"seed": "...", "week": "2026-W47", "size": 10}`: writes the
  worksheet and returns the file names and counts (never the folder).
* Command line: `python scripts/transcript_export.py sample --seed <seed> [--week 2026-W47] [--size 10] [--out-dir DIR]`.

## Access

Every `/api/review` route sits behind the console's access code: the app-wide access gate, and a
check on the router itself so the routes stay closed even if the gate's list of open paths changes.
With no access code set (a run on this machine only) they are open, like the console.
