# Ranking rules and neutrality controls (RR-71, RR-72)

Rules decide, the AI explains. This page is for the broker's compliance team and for whoever
answers the question "is this software doing the broking?". The short answer: no. The order in
which insurers are shown is set by a rule file that the broker's compliance team owns, versions
and signs off; the software applies the version in force and logs, for every comparison, which
version it applied and why each insurer was shown.

## 1. The rule file (RR-71)

`app/data/ranking_rules.json` (or the file named by `RENEWALS_RANKING_RULES_FILE`) is the only
thing that orders insurers besides price. Code: `app/quotes/ranking_rules.py`; it is applied by
`app.quotes.compare.order` and `app.quotes.compare.shortlist`.

Each version has:

| Field | Meaning |
| --- | --- |
| `version` | Whole number, higher than the one before. Never change an approved version: add a new one. |
| `effective_from` | Date and time with its offset, e.g. `2026-11-01T00:00:00+05:30`. |
| `change_note` | What changed and why, in plain words. |
| `rules` | The rules (table below). |
| `drafted_by` | `{"name", "role"}` of the author. |
| `approval` | Missing while it is a draft. Once signed: `{"approved_by", "role", "approved_at", "rules_sha256"}`. |

### Allowed rules

Only these keys are accepted; any other key refuses the file, and so does any key or value that
names money paid to the broker (commission, payout, brokerage, incentive and similar words).

| Rule | Allowed values | Version 1 |
| --- | --- | --- |
| `current_insurer_first` | `true` only, for now (see below) | `true` |
| `order_rest_by` | `premium_low_to_high` only | `premium_low_to_high` |
| `equal_premium_tie_break` | `insurer_code` only | `insurer_code` |
| `shortlist_lowest_count` | `3` only, for now (see below); the file format takes 1 to 9 | `3` |
| `group_insurer_codes` | panel codes of insurers in the broker's group (RR-72) | not set (none) |
| `group_share_cap_percent` | above 0, at most 100 (RR-72) | not set (25) |
| `group_share_warn_percent` | above 0, at most the cap (RR-72) | not set (20) |
| `next_best_non_group` | `true` / `false` (RR-72) | not set (`true`) |

A new kind of rule needs a code change and a new approval; the file cannot invent one.

### What owners are told limits what the file may change

The prices card, its Hinglish copy, the re-priced card, the all-insurers list and the assistant all
tell the owner how the insurers were picked: "your current insurer, then the three lowest
premiums". The rule file may not make that statement false. Until that wording follows the file, a
version must keep `current_insurer_first: true` and `shortlist_lowest_count: 3`. A version with any
other value gets the status `not applied: the owner-facing wording states a different rule`, even
when it is signed. Its `problems` (at `/api/ranking/rules` and in
`python -m app.quotes.ranking_rules`) name the wording. The previous approved version stays in force.

The wording lives in (follow-ups for their owners, so these rules can change):

* `app/engine/cards.py`: `prices.footer`, `prices.footer_also`, `all.footer`;
* `app/engine/cards_more.py`: the same three keys in Hinglish;
* `app/engine/cards_reprice.py`: `prices.footer_choice`;
* `app/ai/render.py`: the price-card lines the assistant writes;
* `app/ai/tools.py`: the `show_options` / `compare_insurers` descriptions ("the four shown first");
* `app/ai/prompt.py`.

### Approval and which version is in force

* A version is **approved** only when `approval.rules_sha256` equals the SHA-256 of its `rules`
  written as canonical JSON (keys sorted, no spaces: `json.dumps(rules, sort_keys=True,
  separators=(",", ":"))`), and the approver is not the author. Statuses: `approved`, `draft`,
  `approval does not match the rules` (edited after sign-off), `approved by its own author`,
  `approval is incomplete`.
* The approver's name is compared with the author's after these steps:
  * compatibility forms are folded (NFKC: fullwidth letters, no-break spaces);
  * invisible format characters are dropped (Unicode category Cf: zero-width spaces and joiners,
    soft hyphens, byte-order marks);
  * the Greek and Cyrillic letters most often mistaken for Latin ones are read as Latin;
  * case is folded, runs of spaces become one, and punctuation is trimmed at both ends.

  So `Operations  lead (sample).`, or the name with a zero-width space or a Cyrillic `а`, counts
  as the author `Operations lead (sample)`. This is a typo guard, not a full confusables check (see
  what the digest does not prove, below). Use distinct people, not respellings.
* The version **in force** is the highest-numbered approved version whose `effective_from` and
  `approved_at` have both come. Edits to the file apply without a restart.
* With no approved version in force, or a file that cannot be read or is refused, the built-in
  neutral order applies (reported as version 0: current insurer first, then premium low to high,
  three lowest). The problem is logged and shown at `/api/ranking/rules`; it is never hidden.
* `python -m app.quotes.ranking_rules` prints each version, its status and the digest to sign.

### What `rules_sha256` proves, and what it does not

* **It proves** the `rules` of a version are byte-for-byte (in canonical form) the rules the
  approval record was written for. Any later edit to those rules, however small, voids the
  approval, and the product falls back to the previous approved version.
* **It does not prove who approved.** It is a plain, unkeyed SHA-256. Anyone who can edit the file
  can change the rules, recompute the digest and write a new approval under any name. The names,
  roles and times in `approval` are what the file says, not a signature.
* Proof of who approved comes from outside the file: the change history of the file (who committed
  or merged each version, after which review), or a keyed signature, which is a follow-up. Keep
  the rule file under reviewed change control, and have compliance approve the change itself.

### Every comparison is logged

Each `order` and `shortlist` on a stored quote set appends one line to
`<folder of the database>/ranking_log.jsonl` (append-only). The same decision for the same quote
set is written once per run. "The same quote set" includes its creation time, so after a demo reset
that reuses quote-set ids the new decisions are written again; a reused id with a new creation time
also clears what the process remembers (`ranking_rules.forget_logged()` does the same by hand).
A line holds the time, renewal, quote set, purpose (`order` or `shortlist`), the rule version, its
digest, whether it was approved and by whom, and for each insurer shown its position, premium and reasons:

| Reason code | Meaning |
| --- | --- |
| `current_insurer` | the owner's current insurer; the rule file puts it first |
| `lowest_premium` | one of the N lowest premiums (of the other insurers) |
| `answered` | gave a price; the full list shows every insurer that answered |
| `asked_by_owner` | the owner named this insurer |

A failure to write the log never stops a card. `compare.compare` lays out facts for insurers
already chosen and logs nothing of its own.

### The approval record for the console

`GET /api/ranking/rules` (behind the console's access gate, read-only) returns the version in
force and every version with its status, author, approver, role, approval time, digest and
whether it is in force. Showing it on the console page is a follow-up.

## 2. Neutrality controls (RR-72)

Code: `app/quotes/neutrality.py`; endpoints in `app/api/ranking.py`; export script
`scripts/neutrality_export.py`.

### Group insurers and the cap

`group_insurer_codes` in the rule file names the panel insurers that belong to the broker's own
group. The shipped version 1 names none, so nothing below changes what the demo shows.

**Regulation (reference to confirm with compliance):** IRDAI (Insurance Brokers) Regulations
2018, Reg 37 caps the business a broker places with insurers of its own group at 25%.

How the product measures it (orchestrator's decision):

* **Policies, not premium.** The share is group-insurer policies issued divided by all policies
  issued through this product. Premium totals are shown for information only.
* **Rolling 12 months** is the cap measure: the 12 months ending today (for a report, ending on the
  report's last day, or today while the month is still running).
* The report also has a **financial-year view** (1 April to date) and a **calendar-month view**.
* **Sample-history policies are left out** (renewals marked `is_sample_history`); each view says
  how many were left out.
* **Status**: `within the cap`, `near the cap` (at or above `group_share_warn_percent`, 20 by
  default), `over the cap` (above `group_share_cap_percent`, 25 by default), `no placements in this
  period`, or `no group insurer named in the rule file`.
* The status is judged on the **exact** share (group policies divided by all policies, compared
  as fractions). `count_share_percent` is rounded to one decimal for display only. 126 of 503
  (25.0497%) shows as `25.0` but is `over the cap`, and 99 of 496 (19.96%) shows as `20.0` but is
  `within the cap`. The alert message gives the exact counts, and enough decimals that the shown
  figure never lands on the other side of the cap or the warning (`126 of 503 ... (25.05%`).
* **Monitoring and alerting only.** Near or over the cap, each view carries an `alert` (level and
  a plain message); the export script prints it and records its level in the audit row. The
  product never re-ranks or changes what an owner is shown to meet the cap: acting on the alert is
  the broker's decision. Showing the alert on the console page is a follow-up.

### Next-best non-group option

When a group insurer **leads** a comparison (it is shown first, for example as the owner's current
insurer, or it has the lowest premium of all insurers that answered), the lowest premium from an
insurer outside the group is shown as well:

* already on the card: its row gets the extra reason `next_best_non_group`;
* not on the card (the group fills it): it is added at the end, with that reason.

Nothing is re-ordered. `next_best_non_group: false` in an approved version turns this off. Each
decision line in the log carries `group_insurer_leads`, `next_best_non_group`, `next_best_added` and,
per insurer, `group_insurer`.

**Known limitation.** When a group insurer leads and the group fills the card, the added row is
shown, but the card wording does not explain it yet. The footer still says "showing 5 of 10 insurers
by a fixed rule: your current insurer, then the three lowest premiums", and the reason is only in
the decision log. This applies only to a version that names `group_insurer_codes` (the shipped
version names none). Such a version carries this in its `known_limitations` field at
`/api/ranking/rules` (and at the top level for the version in force), and the rule file's `_about`
says it too. Before compliance approves a version that names group insurers, the card owners
(`app/engine/cards.py`, `cards_more.py`, `cards_reprice.py`) should add a line that names the
group insurer and explains the extra row.

### Reason log

`neutrality.reason_log(conn, "YYYY-MM")` and `GET /api/ranking/log?month=YYYY-MM` list every
showing of prices (audit `quotes_shown`) with the decision that produced the card: the rule
version, its digest, whether it was approved and by whom, and why each insurer was shown. The
decision is matched by renewal, quote set (created at the same moment, so an id reused after a
demo reset never matches), time and the insurers on the card's Choose rows. A showing with no
logged decision (for example sample history written before RR-71) has `decision_logged: false`.

### Monthly export

    python scripts/neutrality_export.py                     # last month, into <var>/exports
    python scripts/neutrality_export.py --month 2026-11 --out some/folder

Writes `neutrality-YYYY-MM.json` (approval record, rolling 12-month, financial-year and month
shares, placements, every showing with reasons) and `neutrality-YYYY-MM.csv` (one row per insurer shown per showing),
and audits `neutrality_export_made`. `GET /api/ranking/export?month=YYYY-MM` returns the same JSON
without writing or auditing anything. No owner name or mobile number is exported.

### Console endpoints (read-only, behind the access gate)

| Route | What |
| --- | --- |
| `GET /api/ranking/rules` | approval record: versions, status, author, approver, in force |
| `GET /api/ranking/neutrality?month=` | rolling 12-month share against the cap (with alert), financial-year and month views |
| `GET /api/ranking/log?month=&renewal_id=&limit=` | the reason log |
| `GET /api/ranking/export?month=` | the monthly export as JSON |

Showing these on the console page is a follow-up (console files belong to another branch).
