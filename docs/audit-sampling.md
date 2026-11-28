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

Phone numbers written inside any text are masked the same way, however they are written. Masking is
the default: a chain of digit groups is masked once it holds 10 digits or more, whatever letters stand
around it. Between two groups may stand a run of whitespace of any length (space, tab, no-break, thin,
narrow, em or ideographic space), or up to six punctuation separators with any whitespace around each:
any dash or minus sign, a dot or middle dot, a slash,
an underscore, or a bracket; a chain may start with `+` or a bracket. So `00000 00195`, `000-000-0194`,
`00-00-00-0195`, `+91 00-00-00-0195`, `00.00.00.0195`, `00000/00195`, `00000 / 00195`,
`00000<tab>00195`, `(01582) 123456`, `(00000) 00195`, `+91 (0) 00000 00195`, `MOB NO-0000000182`,
`PH-+910000000181`, `WA-910000000179`, `0000000180pls`, `wa.me/910000000101` and `tel:+91-00000-00102`
are all masked. The matching is linear in the length of the text (no backtracking over a run of spaces),
so a padded owner message cannot stall an export. Invisible characters (every Unicode format character, such as a zero-width space or
joiner, a directional mark or isolate, a word joiner, a byte-order mark or a soft hyphen, and a few code
points that draw nothing) are dropped where they stand between digits or separators, so a number with
one between every digit is still masked; a combining mark floating on a separator space is dropped the
same way. Between letters (a Hindi conjunct joiner or vowel sign, an accent, an emoji
sequence) they are left alone. Several numbers in a row are masked one by one. Only three things are left as they are:
amounts after a currency sign or word (`₹1,08,00,000`, `Rs. 1200000000`, `INR 1200000000`; a lower-case
`rs` glued to digits is not taken as one), real dates and times standing on their own (day 1 to 31,
month 1 to 12, year 19xx or 20xx: `2026-12-16`, `16/11/2026 10:30`; a date shape right after a digit and
a separator, as in `98-12-11-2026`, is the tail of a longer number and is masked), and the product's own
ids (`DEMO-HDFC_ERGO-2025-100101`, `DEMO-PAY-0A1B2C`, `V2-RNW-000101`, `q-1-SBI_GENERAL`, registrations
such as `HR26DM0404`). Any other long number, for example another firm's reference, an epoch timestamp or
a large amount written with no currency sign, is masked too: hiding a number that was not a phone is the
safe mistake.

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
has one row per message. A renewal id that is not a positive SQLite id is a 404; a date or week at the
very edge of the calendar (year 1 or 9999) is a 400.

## The weekly verification sample

* **The week** is an ISO week (`2026-W47`: Monday 00:00 to the next Monday 00:00, India time). Left
  out, it is the last complete week before the clock's now. The script takes `--today YYYY-MM-DD`
  to choose that clock; the code takes `now=`.
* **The pool** is every renewal with at least one message in the week.
* **Classes.** Each conversation gets flags, and one class: its first flag in this order.
  1. `opt_out`: an opt-out step in the week (`opted_out`, `opt_out_confirm_offered`,
     `opt_out_confirm_declined`, or `opted_in` when START gives consent back); a message refused in the
     week because the owner had opted out; or an opt-out made before the week ended that was still in
     force when the week began. So an owner who stopped messages in an earlier week and writes again
     (and must get only the fixed "Messages are stopped" line) is in this class, and so is one who
     types START.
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
  `[ ] needs compliance` and room for notes. Each conversation's flag line says whether the owner is
  opted out now (`opted out: yes` or `no`). Only the worksheet's own words start a line. Every stored
  value (message text, the seed, owner name, ids, states, templates, tool names and figure keys) has its
  line breaks and control characters turned into spaces and its Markdown escaped, and message text is
  quoted, so nothing in the data can tick a box or add a heading. A seed with a line break, tab or
  other control character is refused (400 from the API, exit 2 from the script). An empty week still
  gets a worksheet that says there was nothing to review.
* **Never overwritten.** Worksheet files are created new, never replaced: a second write for the same
  week, seed and size (a double click, or a re-draw after the data changed) is refused with 409 from
  the API and exit 2 from the script, and the existing files, with any ticks a reviewer made, are kept.
  To draw again, use another seed or move the old files away.

Routes:

* `GET /api/review/counts?week=2026-W47`: counts by class only.
* `GET /api/review/sample?seed=...&week=2026-W47&size=10`: the sample, masked.
* `POST /api/review/worksheets` with `{"seed": "...", "week": "2026-W47", "size": 10}`: writes the
  worksheet and returns the file names and counts (never the folder); 409 when that worksheet already exists.
* Command line: `python scripts/transcript_export.py sample --seed <seed> [--week 2026-W47] [--size 10] [--out-dir DIR]`.

## Access

Every `/api/review` route sits behind the console's access code: the app-wide access gate, and a
check on the router itself so the routes stay closed even if the gate's list of open paths changes.
With no access code set (a run on this machine only) they are open, like the console.
