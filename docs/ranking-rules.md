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
| `current_insurer_first` | `true` / `false` | `true` |
| `order_rest_by` | `premium_low_to_high` only | `premium_low_to_high` |
| `equal_premium_tie_break` | `insurer_code` only | `insurer_code` |
| `shortlist_lowest_count` | 1 to 9 | `3` |
| `group_insurer_codes` | panel codes of insurers in the broker's group (RR-72) | not set (none) |
| `group_share_cap_percent` | above 0, at most 100 (RR-72) | not set (25) |
| `group_share_warn_percent` | above 0, at most the cap (RR-72) | not set (20) |
| `next_best_non_group` | `true` / `false` (RR-72) | not set (`true`) |

A new kind of rule needs a code change and a new approval; the file cannot invent one.

### Approval and which version is in force

* A version is **approved** only when `approval.rules_sha256` equals the SHA-256 of its `rules`
  written as canonical JSON (keys sorted, no spaces: `json.dumps(rules, sort_keys=True,
  separators=(",", ":"))`), and the approver is not the author. Statuses: `approved`, `draft`,
  `approval does not match the rules` (edited after sign-off), `approved by its own author`,
  `approval is incomplete`.
* The version **in force** is the highest-numbered approved version whose `effective_from` and
  `approved_at` have both come. Edits to the file apply without a restart.
* With no approved version in force, or a file that cannot be read or is refused, the built-in
  neutral order applies (reported as version 0: current insurer first, then premium low to high,
  three lowest). The problem is logged and shown at `/api/ranking/rules`; it is never hidden.
* `python -m app.quotes.ranking_rules` prints each version, its status and the digest to sign.

### Every comparison is logged

Each `order` and `shortlist` on a stored quote set appends one line to
`<folder of the database>/ranking_log.jsonl` (append-only; the same decision is written once per
run): time, renewal, quote set, purpose (`order` or `shortlist`), the rule version, its digest,
whether it was approved and by whom, and for each insurer shown its position, premium and reasons:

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
