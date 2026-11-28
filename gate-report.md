GATE PASSED

# Gate report: RR-26 compliance pack (`rr-26-compliance-pack`), round 3

Checked out read-only at `origin/rr-26-compliance-pack` (HEAD `cbe9264`), diff `origin/main...HEAD`. No key in this VM: every suite ran with `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were NOT run here.** A separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| F1 | Previous finding 1 (`policy_issued` listed "number of insurers on the panel") | **Fixed.** See below |
| 1 | `git diff --stat` scope | 9 files, all in scope: `docs/compliance/*.md` (7 new), `scripts/compliance_pack.py`, `tests/test_rr26_compliance_pack.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/PRD.md, docs/KNOWN_ISSUES.md, scripts/*smoke*, scripts/demo_check.py, or any product code. The fix commit `7763ed5` touched only the script, the test and the generated register |
| 2 | Full no-key pytest | **4145 passed** in 112.65 s, 0 failed, 0 skipped. ui_smoke caused no failures |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 2c | `tests/test_rr26_compliance_pack.py` alone | 23 passed |
| 2d | `scripts/compliance_pack.py --check` | rc 0: the committed register and Hinglish file match the code |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server and its `python -m app` child both stopped |
| 4a | New tests against a `git archive origin/main` copy | Fail: 2 failed, 19 errors. The script does not exist on main |
| 4b | New test `test_panel_count_is_not_listed_where_it_is_not_printed` against the round-2 script (`f1cccb2`) | Fails, as it should: `'number of insurers on the panel' not in [...]` (1 failed, 22 passed). Passes on the branch |
| 4c | Adversarial probes (12) | All caught. See below |
| 4d | Engine path (demo DB after demo_check) | The register's `renewal_first` sample equals the engine-sent text for Rohan once the date is swapped (25 Dec to 28 Dec). The buttons match, and so does the fixed structure of `policy_issued`. The engine printed "HDFC ERGO" and "SBI General" from the panel lookup, as the new variable label says |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `0718550`), no conflicting files |

### F1 reproduction

I wrote my own probe instead of reusing the writer's. It renders `policy_issued` (with and without the document) and the `renewal_first` marketing variant, swapping `templates._panel` each time:

| Panel swap | `policy_issued` changes? | `renewal_first` (marketing) changes? |
|---|---|---|
| Original two-entry `{"A","B"}` dict | yes (name lookup falls back to code) | yes |
| Real panel + 1 insurer | **no** | yes ("from 11 insurers") |
| Real panel cut to the record's insurer only | **no** | yes |
| Rename the record's insurer only | yes | no |

After the fix, `variables_of` says:
- `policy_issued`: "insurer display name (panel file)", and no longer "number of insurers on the panel".
- `renewal_first` marketing: "number of insurers on the panel", but not the display name.

Both match the code (`app/channel/templates.py:203` uses `len(_panel())`; `:344` uses `_panel().get(...)`). The committed register line 244 shows the corrected list. The writer added a regression test.

### Adversarial probes

Each probe ran in a throwaway copy of the branch, never in the repo.

| Probe | Test result | `--check` |
|---|---|---|
| Add an insurer to `app/data/insurer_panel.json` | 2 failed | rc 1 |
| Rename HDFC_ERGO's display name in the panel file | 2 failed | rc 1 |
| One-word wording change in `_policy_issued` | 2 failed | rc 1 |
| Change the STOP line | 2 failed | rc 1 |
| Flip `payment_failed` to marketing in `TEMPLATE_META` | 2 failed | rc 1 |
| Change one Hinglish line in `cards_more.py` | 2 failed | rc 1 |
| Hand-edit the register (drop a variable) | 2 failed | rc 1 |
| Hand-edit the register (put the panel count back under `policy_issued`) | 3 failed (includes the new test) | rc 1 |
| Add "Compliant" to README.md | 1 failed | n/a (hand doc) |
| Add "Approved by legal." to open-items.md | 1 failed | n/a |
| Add "Rs 2 per delivered message" to data-handling.md | 1 failed | n/a |
| URLs in the pack | only `example.com` placeholders | n/a |

## Findings

None.

Note, not a finding: the panel probe checks the count and the display name of the record's insurer only. A future template that printed *other* insurers' names would not get a separate label. It would still be caught by the drift check (`--check` and `test_register_matches_the_code`), because the wording is regenerated. No current template does this.

## Doc lines for the orchestrator

- RR-26 gate r3: passed. Run Claude-mode demo_check and llm_smoke locally before merging (not run in the cloud gate: no key).
- To regenerate the compliance pack after any template, panel-file or Hinglish change: `python scripts/compliance_pack.py`. CI-style check: `python scripts/compliance_pack.py --check`.
