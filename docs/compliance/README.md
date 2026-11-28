# Compliance pack (RR-26)

A working pack for an insurance professional and the customer's compliance team to review. It describes what the
code does today and lists what nobody here has confirmed. **It is not legal advice and makes no claim that anything
meets a law, an IRDAI rule or a Meta policy.** Where a rule matters and has not been checked, it is in
[open-items.md](open-items.md) as a question.

| File | What it holds | How it is made |
|---|---|---|
| [template-register.md](template-register.md) | The eight templates: intended Meta category (UTILITY or MARKETING) with reasoning, variables, owner-facing wording | Generated from `app/channel/templates.py` by `scripts/compliance_pack.py` |
| [hinglish-wording.md](hinglish-wording.md) | Fixed Hinglish card and button lines, all pending native-speaker review | Generated from `app/engine/cards_more.py` |
| [assistant-wording-rules.md](assistant-wording-rules.md) | The rules the assistant's wording follows, and where each is enforced | Written; points at PRD and code |
| [consent-and-opt-out.md](consent-and-opt-out.md) | Summary of consent, STOP, START and the reminder gate | Written; points at PRD 4.2 and 4.8 |
| [data-handling.md](data-handling.md) | What personal data is held, where it goes, what is not decided | Written; points at `docs/security/` |
| [open-items.md](open-items.md) | Open items for an insurance professional and the customer's compliance team | Written |

## Keeping the generated files true

```
python scripts/compliance_pack.py          # rewrite the two generated files from the code
python scripts/compliance_pack.py --check  # exit 1 if they differ from the code
```

`tests/test_rr26_compliance_pack.py` fails when a committed generated file differs from what the code gives now.
Change the wording in code, rerun the script, commit both.

All data in this pack is synthetic (Rohan Mehta, Demo Motors Insurance Broking, example.com, `DEMO` numbers). No
Halley Desk prices or commercial terms appear anywhere in it.
