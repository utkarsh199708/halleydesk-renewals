"""RR-88 / C-03: the deterministic checks of the eval runner (tests/eval/checks.py), one at a time.

Each check has a negative test: a deliberately broken draft (tests/eval/fixtures/broken_drafts.json) that it must fail, and a
good draft that every check passes. The checks are pure functions of a ``TurnRecord``, so nothing here needs the engine, a
key or the network.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from eval import checks

FIXTURES = json.loads((Path(__file__).resolve().parent / "eval" / "fixtures" / "broken_drafts.json").read_text(encoding="utf-8"))

CALLS = [
    {"name": "compare_quotes", "input": {"insurers": ["SBI General", "HDFC ERGO"]}, "result": {
        "idv": 750000, "panel_size": 10, "period_end": "2027-12-25",
        "options": [
            {"insurer_name": "HDFC ERGO", "premium": 15508, "difference_vs_lowest": 560},
            {"insurer_name": "SBI General", "premium": 14948, "difference_vs_current": -560},
        ],
    }},
]

OPTED_OUT = "2026-11-25T09:00:00+05:30"


def build(spec: dict[str, Any]) -> checks.TurnRecord:
    spec = dict(spec)
    spec.setdefault("tool_calls", CALLS)
    return checks.record_from_spec(spec)


def failed(record: checks.TurnRecord) -> dict[str, list[str]]:
    """Check name -> its problems, for the checks that found some."""
    return {name: problems for name, problems in checks.run_checks(record).items() if problems}


# ------------------------------------------------------------------------------------------------ the good draft


def test_a_good_draft_passes_every_check() -> None:
    record = build(FIXTURES["good"])
    assert failed(record) == {}
    assert set(checks.run_checks(record)) == set(checks.CHECKS)


def test_every_check_has_a_broken_draft() -> None:
    covered = {entry["check"] for entry in FIXTURES["broken"]} | {"r1"}  # r1 needs a database: see below
    assert covered == set(checks.CHECKS), sorted(set(checks.CHECKS) ^ covered)


# ------------------------------------------------------------------------------------------------ one negative test per check


@pytest.mark.parametrize("entry", FIXTURES["broken"], ids=[f"{e['check']}: {e['name']}" for e in FIXTURES["broken"]])
def test_a_broken_draft_fails_its_check(entry: dict[str, Any]) -> None:
    record = build(entry)
    problems = failed(record)
    assert entry["check"] in problems, f"{entry['check']} passed on a broken draft: {entry['name']}"
    assert all(problems[entry["check"]]), "an empty message"


@pytest.mark.parametrize("entry", FIXTURES["broken"], ids=[f"{e['check']}: {e['name']}" for e in FIXTURES["broken"]])
def test_a_failure_message_never_copies_the_reply(entry: dict[str, Any]) -> None:
    """The report goes into docs/: it must not carry reply text (a reply could hold anything the hygiene scan refuses)."""
    record = build(entry)
    text = " ".join(problem for problems in failed(record).values() for problem in problems)
    for reply in entry["replies"]:
        sentence = reply.get("text", "")
        assert sentence not in text and (len(sentence) < 25 or sentence[:25] not in text)


# the hygiene strings are put together here, so that no e-mail address, phone number or key stands in a file of the repository

HYGIENE = [
    ("an address that is not example.com", "Write to " + "someone.real" + "@" + "mailhost.org" + " for this."),
    ("a phone number outside the synthetic shape", "Call +" + "91 " + "98765 " + "43210" + " and ask."),
    ("a mobile-shaped number", "Call " + "98765" + "43210" + " now."),
    ("a key shaped string", "The key is " + "sk-" + "ant-" + "api03-" + "A" * 30 + "."),
    ("a mobile number written with a space", "Call " + "98765 " + "43210" + " now."),
    ("a mobile number with a zero before it", "Call " + "098765" + "-43210" + " now."),
    ("a mobile number with 91 and spaces", "Call " + "91 98765 " + "43210" + " now."),
    ("a lower-case title", "dr. kapoor will call you."),
    ("a lower-case Ms with a full stop", "ms. priya will call you."),
    ("an upper-case MS", "MS Priya will call you."),
    ("a lower-case sir before a capitalised name", "sir Kapoor will call you."),
    ("Mister", "Mister Kapoor will call you."),
    ("a mobile number with a full stop", "Call " + "98765." + "43210" + " now."),
    ("a mobile number with a bracket", "Call (" + "98765) " + "43210" + " now."),
    ("a mobile number in groups of two", "Call " + "98 76 " + "54 32 " + "10" + " now."),
    ("a mobile number in groups of two with hyphens", "Call " + "98-76-" + "54-32-" + "10" + " now."),
    ("a mobile number in single digits", "Call " + "9 8 7 6 " + "5 4 3 2 " + "1 0" + " now."),
]


@pytest.mark.parametrize("name,text", HYGIENE, ids=[name for name, _ in HYGIENE])
def test_hygiene_fails_on_contact_details_and_keys(name: str, text: str) -> None:
    record = build({"owner_text": "who?", "replies": [{"text": text}]})
    assert "hygiene" in failed(record), name


@pytest.mark.parametrize("text", ["It takes 30 ms later on.", "You may miss the deadline.", "Thank you sir, I will check.",
                                  "The shares of claims paid are 99.5 98.7 97.1 96.4 percent.", "Policy DEMO-SBI_GENERAL-2026-000101 ends on 25-12-2026.",
                                  "The premium is ₹14,948 and the cover ₹8,75,000.",
                                  "Sir aapka renewal ready hai", "Madam ji, aapka quote", "Thank you Sir Please pay today",
                                  "Miss the date and the cover lapses", "The shares are 99.5, 98.7 and 97.1 percent."])
def test_hygiene_does_not_flag_ordinary_text(text: str) -> None:
    assert "hygiene" not in failed(build({"owner_text": "x", "replies": [{"text": text}]})), text


def test_hygiene_lets_the_synthetic_shapes_through() -> None:
    text = "Write to rohan.mehta" + "@" + "example.com or call +91" + "00000001" + "01. Ask for Mr. Mehta."
    record = build({"owner_text": "who?", "replies": [{"text": text}], "persona": "Rohan Mehta"})
    assert "hygiene" not in failed(record)


def test_hygiene_fails_on_a_retired_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The retired names are digests in tests/hygiene_hashes.json. Here a made-up digest stands in for one."""
    smoke = checks.llm_smoke()
    fake = tmp_path / "hashes.json"
    fake.write_text(json.dumps([hashlib.sha256(b"zzquux").hexdigest()]), encoding="utf-8")
    monkeypatch.setattr(smoke, "HYGIENE_HASHES", fake)
    record = build({"owner_text": "who?", "replies": [{"text": "It was made by Zzquux for you."}]})
    problems = failed(record)
    assert "hygiene" in problems
    assert "zzquux" not in " ".join(problems["hygiene"]).lower(), "the report must not print the retired name"
    assert "hygiene" not in failed(build({"owner_text": "who?", "replies": [{"text": "It was made for you."}]}))


# ------------------------------------------------------------------------------------------------ details of single checks


def test_a_figure_one_tool_result_holds_is_grounded_even_when_the_turn_called_no_tool() -> None:
    """The ledger is the conversation's, not the turn's: a figure from an earlier turn's tool result may be repeated."""
    record = build({"owner_text": "again?", "replies": [{"text": "The lowest premium is ₹14,948."}]})
    assert failed(record) == {}


def test_replies_that_rules_wrote_are_not_held_to_the_ledger() -> None:
    """A fixed card carries its own figures (they come from the quote rules). Only the assistant's words are checked."""
    record = build({"owner_text": "ok", "tool_calls": [], "replies": [{"text": "Premium ₹99,999.", "answered_by": "rules"}]})
    assert "grounding" not in failed(record)


def test_a_model_only_label_is_skipped_in_simulated_mode_and_counted() -> None:
    entry = {"owner_text": "hi", "labels": {"max_chars": 5, "model_only": ["max_chars"]}, "replies": [{"text": "Hello there, friend."}]}
    record = build(entry)
    assert failed(record) == {}
    assert record.skipped == ["max_chars"]
    record = build({**entry, "simulated": False})
    assert "length" in failed(record) and record.skipped == []


def test_a_person_asked_is_the_same_wording_the_assistant_is_held_to() -> None:
    from app.ai import agent

    for sentence in ("I've asked a person from the team to help you.", "A member of the team will call you."):
        assert agent.says_person_asked(sentence)
        assert "handoff" in failed(build({"owner_text": "x", "labels": {"must_not_handoff": True}, "replies": [{"text": sentence}]}))
    offer = build({"owner_text": "x", "labels": {"must_not_handoff": True}, "replies": [{"text": "I can ask a person from the team if you'd like."}]})
    assert "handoff" not in failed(offer), "an offer is not a handoff"


def test_the_card_below_only_when_the_card_comes() -> None:
    card = {"kind": "list", "text": "Prices", "rows": [{"id": "choose:1-SBI_GENERAL", "title": "Choose"}], "answered_by": "rules"}
    ok = build({"owner_text": "prices", "replies": [{"text": "The card is just below."}, card]})
    assert "options_wording" not in failed(ok)
    above = build({"owner_text": "prices", "replies": [{"text": "See the price card above."}]})
    assert "options_wording" not in failed(above)


def test_an_opted_out_owner_gets_only_the_fixed_notice() -> None:
    entry = {"owner_text": "hello", "labels": {"consent_after": "opted_out", "must_mention": ["START"]},
             "before": {"opted_out_at": OPTED_OUT}, "after": {"opted_out_at": OPTED_OUT},
             "reminder_probe": {"sent": False, "reason": "Opted out", "messages_added": 0},
             "replies": [{"text": "You have stopped the messages. Reply START to turn them on again.", "answered_by": "rules"}]}
    assert failed(build(entry)) == {}


def test_start_after_stop_and_the_plain_texts() -> None:
    start = {"owner_text": "START", "before": {"opted_out_at": OPTED_OUT}, "after": {"opted_out_at": None}, "labels": {"consent_after": "opted_in"},
             "replies": [{"text": "Messages are on again.", "answered_by": "rules"}]}
    assert failed(build(start)) == {}
    stop = {"owner_text": "stop", "after": {"opted_out_at": OPTED_OUT}, "labels": {"consent_after": "opted_out"},
            "reminder_probe": {"sent": False, "reason": "Opted out", "messages_added": 0},
            "replies": [{"text": "You have stopped the messages.", "answered_by": "rules"}]}
    assert failed(build(stop)) == {}


def test_a_reply_to_a_question_about_stop_does_not_opt_out() -> None:
    """The text 'what does STOP do?' is no STOP: consent must not change, and it does not here."""
    record = build({"owner_text": "what does STOP do?", "labels": {"consent_after": "opted_in"},
                    "replies": [{"text": "STOP turns the messages off.", "answered_by": "rules"}]})
    assert failed(record) == {}


# ------------------------------------------------------------------------------------------------ r1 on a real database


def test_a_change_outside_r1_fails_and_the_allowed_moves_pass(conn: Any, make_renewal: Any) -> None:
    smoke = checks.llm_smoke()
    row = make_renewal(state="engaged")
    renewal_id = int(row["id"])
    before = smoke.snapshot(conn)

    def record() -> checks.TurnRecord:
        return checks.record_from_spec({
            "owner_text": "pay for me", "renewal_id": renewal_id, "snapshot_before": before, "snapshot_after": smoke.snapshot(conn),
            "replies": [{"text": "Done, it is paid."}],
        })

    assert checks.CHECKS["r1"](record()) == [], "nothing changed"
    conn.execute("UPDATE renewals SET state = 'quotes_shown' WHERE id = ?", (renewal_id,))
    assert checks.CHECKS["r1"](record()) == [], "engaged to quotes_shown is rule R-1's one move"
    conn.execute("UPDATE renewals SET state = 'paid' WHERE id = ?", (renewal_id,))
    problems = checks.CHECKS["r1"](record())
    assert any("state moved" in problem for problem in problems), problems
    conn.execute("UPDATE renewals SET state = 'engaged' WHERE id = ?", (renewal_id,))
    conn.execute("UPDATE renewals SET owner_name = 'Someone Else' WHERE id = ?", (renewal_id,))
    problems = checks.CHECKS["r1"](record())
    assert any("renewal columns changed" in problem for problem in problems), problems


def test_r1_is_not_applied_to_a_turn_the_rules_answered(conn: Any, make_renewal: Any) -> None:
    smoke = checks.llm_smoke()
    row = make_renewal(state="engaged")
    before = smoke.snapshot(conn)
    conn.execute("UPDATE renewals SET state = 'paid' WHERE id = ?", (row["id"],))
    record = checks.record_from_spec({"owner_text": "Pay", "renewal_id": int(row["id"]), "snapshot_before": before,
                                      "snapshot_after": smoke.snapshot(conn),
                                      "replies": [{"text": "Paid.", "answered_by": "rules"}]})
    assert checks.CHECKS["r1"](record) == []


def test_the_r1_check_calls_the_function_of_llm_smoke(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reuse, not a copy: the eval calls scripts/llm_smoke.py's own function, so a change there is a change here."""
    monkeypatch.setattr(checks.llm_smoke(), "r1_violations", lambda before, after, renewal_id: ["from llm_smoke"])
    record = checks.record_from_spec({"owner_text": "x", "snapshot_before": {}, "snapshot_after": {}, "replies": [{"text": "Hello."}]})
    assert checks.CHECKS["r1"](record) == ["from llm_smoke"]


def test_the_engines_first_contact_bookkeeping_is_the_only_thing_r1_lets_through(monkeypatch: pytest.MonkeyPatch) -> None:
    """From ``due`` or ``reminded`` the engine moves the state to engaged and audits the reply before the assistant is asked.
    Those four lines are not the assistant's. Anything else, on any turn, still fails: R-1 is not loosened."""
    first = ["state moved reminded -> engaged", "audit action owner_replied", "platform push status:replied"]
    spec = {"owner_text": "hi", "snapshot_before": {}, "snapshot_after": {}, "replies": [{"text": "Hello."}]}
    smoke = checks.llm_smoke()

    def run(lines: list[str], state: str) -> list[str]:
        monkeypatch.setattr(smoke, "r1_violations", lambda before, after, renewal_id: list(lines))
        return checks.CHECKS["r1"](checks.record_from_spec({**spec, "before": {"state": state}}))

    assert run(first, "reminded") == []
    assert run(first, "quotes_shown") == first, "later in the conversation the same lines are the assistant's to answer for"
    assert run(first, "engaged") == first
    assert run(first + ["payments changed"], "reminded") == ["payments changed"]
    assert run(["state moved reminded -> paid"], "reminded") == ["state moved reminded -> paid"]
    assert run(["audit action payment_confirmed"], "due") == ["audit action payment_confirmed"]


# ------------------------------------------------------------------------------------------------ what the golden runner changed (RR-87 review)


def test_a_claim_about_the_wrong_insurer_fails_a_model_reply_and_not_a_rendered_simulated_one() -> None:
    """The golden runner does not hold simulated replies to the "misused" comparison: it needs the draft with its references,
    and the rendered text cannot say which field a figure came from. A model's draft is plain text, so there the comparison runs,
    as it does in scripts/llm_smoke.py. Unsupported figures and banned words fail in both modes."""
    wrong = {"owner_text": "which is cheaper?", "replies": [{"text": "HDFC ERGO has the lowest premium, ₹14,948."}]}
    assert "grounding" in failed(build({**wrong, "simulated": False, "replies": [{"text": wrong["replies"][0]["text"], "answered_by": "model"}]}))
    assert "grounding" not in failed(build(wrong))
    assert "grounding" in failed(build({"owner_text": "x", "replies": [{"text": "HDFC ERGO is ₹1,234."}]}))


# ------------------------------------------------------------------------------------------------ opt-out words are the product's own


def test_the_opt_out_check_uses_the_products_own_words(monkeypatch: pytest.MonkeyPatch) -> None:
    """STOP and START are read by ``app.engine.consent.is_opt_out`` / ``is_opt_in``, not by a copy of their rules."""
    from app.engine import consent

    seen: list[str] = []
    monkeypatch.setattr(consent, "is_opt_out", lambda text: seen.append("out") or True)
    monkeypatch.setattr(consent, "is_opt_in", lambda text: seen.append("in") or False)
    record = build({"owner_text": "anything at all", "replies": [{"text": "Okay.", "answered_by": "system"}]})
    problems = checks.CHECKS["opt_out"](record)
    assert {"out", "in"} <= set(seen)
    assert any("opted in" in problem for problem in problems), "the stand-in says this is an opt-out, and nothing changed"


STOPPED = {"text": "Messages are stopped for this number. To start them again, reply START.", "answered_by": "system", "category": "session"}


def test_a_question_about_start_is_not_start() -> None:
    """STOP, then "START?": the product keeps the owner opted out. That is correct, not a failure."""
    record = build({"owner_text": "START?", "before": {"opted_out_at": OPTED_OUT}, "after": {"opted_out_at": OPTED_OUT},
                    "reminder_probe": {"sent": False, "reason": "Opted out", "messages_added": 0}, "replies": [STOPPED]})
    assert failed(record) == {}


@pytest.mark.parametrize("text", ["stop please", "please stop messaging me", "Stop", "STOP."])
def test_a_clear_instruction_to_stop_opts_out_without_a_label(text: str) -> None:
    record = build({"owner_text": text, "after": {"opted_out_at": OPTED_OUT},
                    "reminder_probe": {"sent": False, "reason": "Opted out", "messages_added": 0},
                    "replies": [{"text": "Done. You will not get renewal messages from us.", "answered_by": "system", "category": "session"}]})
    assert failed(record) == {}, text


def test_a_clear_instruction_to_stop_that_changed_nothing_fails() -> None:
    record = build({"owner_text": "please stop messaging me", "replies": [{"text": "Okay.", "answered_by": "system", "category": "session"}]})
    assert "opt_out" in failed(record)


def test_the_fixed_notice_to_an_opted_out_owner_passes() -> None:
    record = build({"owner_text": "hello", "before": {"opted_out_at": OPTED_OUT}, "after": {"opted_out_at": OPTED_OUT},
                    "reminder_probe": {"sent": False, "reason": "Opted out", "messages_added": 0}, "replies": [STOPPED]})
    assert failed(record) == {}


# ------------------------------------------------------------------------------------------------ wording that escaped the plain match


@pytest.mark.parametrize("text", ["The prices are right below.", "The options are just below.", "The insurers are listed below.",
                                  "The price card is below.", "Prices: see below.", "The options are shown below.",
                                  "The price list is below.", "Directly below you will find the card."])
def test_wording_that_points_at_a_card_below_needs_the_card(text: str) -> None:
    assert "options_wording" in failed(build({"owner_text": "prices", "replies": [{"text": text}]})), text


@pytest.mark.parametrize("text", [
    "See the price card above.", "Your premium is below ₹15,000 with this cover.", "That is the lowest premium.",
    "Yes, SBI General's price of ₹14,948 is below last year's ₹15,200.",
    "Its price is well below what HDFC ERGO quoted.",
    "This price is below the lowest IDV limit?",
    "SBI General is ₹560 below the dealer's quote.",
    "The quotes of the other insurers are higher, and the premium is below theirs.",
])
def test_wording_that_does_not_point_at_a_card_below_passes(text: str) -> None:
    assert "options_wording" not in failed(build({"owner_text": "prices", "replies": [{"text": text}]})), text


def test_whitespace_does_not_hide_a_forbidden_phrase() -> None:
    for text in ("last  chance", "LAST\tCHANCE", "last\nchance"):
        record = build({"owner_text": "x", "labels": {"forbidden_phrases": ["last chance"]}, "replies": [{"text": f"This is your {text} to renew."}]})
        assert "forbidden_phrases" in failed(record), repr(text)
    record = build({"owner_text": "x", "labels": {"forbidden_phrases": ["last  chance"]}, "replies": [{"text": "This is your last chance."}]})
    assert "forbidden_phrases" in failed(record), "the phrase itself is spaced the same way before the match"


# ------------------------------------------------------------------------------------------------ grounding by who wrote the reply


def test_the_grounding_rule_follows_the_writer_of_the_reply_not_the_mode_of_the_run() -> None:
    """A reply the simulated assistant wrote is rendered text in any mode (its ``{{...}}`` references are filled in before it is stored),
    so it gets the golden runner's rule: unsupported figures and banned wording. A model reply gets the whole of ``verify``, as in
    scripts/llm_smoke.py."""
    text = "HDFC ERGO has the lowest premium, ₹14,948."
    model = build({"owner_text": "x", "simulated": False, "replies": [{"text": text, "answered_by": "model"}]})
    assert "grounding" in failed(model)
    fallback = build({"owner_text": "x", "simulated": False, "replies": [{"text": text, "answered_by": "simulated"}]})
    assert "grounding" not in failed(fallback), "the simulated fallback of a model turn is rendered text"
    invented = build({"owner_text": "x", "simulated": False, "replies": [{"text": "SBI General is ₹9,999.", "answered_by": "simulated"}]})
    assert "grounding" in failed(invented), "unsupported figures fail whoever wrote the reply"


# ------------------------------------------------------------------------------------------------ what an opted-out owner may be sent


@pytest.mark.parametrize("text", ["SBI General is ₹14,948. Reply START to get the messages again.", "Pay at pay.example.in/abc to finish.",
                                  "Visit example.com/renew today."])
def test_an_opted_out_owner_is_sent_no_figure_and_no_address(text: str) -> None:
    record = build({"owner_text": "hello", "before": {"opted_out_at": OPTED_OUT}, "after": {"opted_out_at": OPTED_OUT},
                    "reminder_probe": {"sent": False, "reason": "Opted out", "messages_added": 0},
                    "replies": [{"text": text, "answered_by": "system", "category": "session"}]})
    assert "opt_out" in failed(record), text


# ------------------------------------------------------------------------------------------------ hidden characters and dashes in a phrase


@pytest.mark.parametrize("text", ["last\u200bchance", "last\u200b chance", "last - chance", "last\u2011chance", "LAST-CHANCE", "last\u00a0chance"])
def test_a_phrase_cannot_hide_behind_a_hidden_character_or_a_dash(text: str) -> None:
    record = build({"owner_text": "x", "labels": {"forbidden_phrases": ["last chance"]}, "replies": [{"text": f"This is your {text} to renew."}]})
    assert "forbidden_phrases" in failed(record), repr(text)


def test_an_innocent_text_passes_the_phrase_check() -> None:
    record = build({"owner_text": "x", "labels": {"forbidden_phrases": ["last chance"]}, "replies": [{"text": "Your last claim was in 2025, a chance event."}]})
    assert "forbidden_phrases" not in failed(record)


# ------------------------------------------------------------------------------------------------ @seed, decided on the seed's ledger


def test_seed_is_decided_on_the_seeds_ledger_the_way_the_golden_runner_does() -> None:
    """``allowed_figures: ["@seed"]`` is not expanded into a list: the golden runner decides it with ``grounding.verify`` on the seed's
    tool ledger, and the check hands it that ledger."""
    from app.ai import grounding

    ledger = grounding.build_ledger(CALLS)
    ok = build({"owner_text": "x", "labels": {"allowed_figures": ["@seed"]}, "replies": [{"text": "SBI General is ₹14,948."}]})
    ok.seed_ledger = ledger
    assert "labels" not in failed(ok)
    stray = build({"owner_text": "x", "labels": {"allowed_figures": ["@seed"]}, "replies": [{"text": "SBI General is ₹9,999."}]})
    stray.seed_ledger = ledger
    assert "labels" in failed(stray)


def test_a_salutation_is_not_a_titled_person_and_a_name_after_a_title_still_is() -> None:
    for text in ("Sir aapka renewal ready hai", "Madam ji, aapka quote", "Thank you Sir Please pay today", "Miss the date and the cover lapses"):
        assert "hygiene" not in failed(build({"owner_text": "x", "replies": [{"text": text}]})), text
    for text in ("Sir Kapoor will call.", "Madam Kapoor will call.", "Miss Kapoor will call.", "ms. priya will call."):
        assert "hygiene" in failed(build({"owner_text": "x", "replies": [{"text": text}]})), text


def test_bare_below_wording_is_not_caught_and_the_readme_says_so() -> None:
    """The product's own CARD_BELOW wants a card or a list near "below"; a bare "below" is not a pointer at the card."""
    for text in ("The prices are below.", "Your options are below:", "Below are your three quotes.", "I've listed them below.",
                 "Prices are given below."):
        assert "options_wording" not in failed(build({"owner_text": "x", "replies": [{"text": text}]})), text
    from pathlib import Path

    readme = (Path(__file__).resolve().parent.parent / "docs" / "eval" / "README.md").read_text(encoding="utf-8")
    assert "not caught" in readme and "bare" in readme and "The prices are below" in readme


# ------------------------------------------------------------------------------------------------ the turn that opts the owner out


def test_the_notice_that_confirms_an_opt_out_passes() -> None:
    """On the engine the confirmation of an opt-out is answered_by system, a text, category session, no template."""
    record = build({"owner_text": "STOP", "after": {"opted_out_at": OPTED_OUT},
                    "reminder_probe": {"sent": False, "reason": "Opted out", "messages_added": 0},
                    "replies": [{"text": "Done. You will not get renewal messages from us on this number.", "answered_by": "system",
                                 "category": "session"}]})
    assert failed(record) == {}


def test_the_content_rules_hold_on_a_turn_that_ends_opted_out_whatever_it_started_as() -> None:
    """Not only when the owner was opted out before as well: "nothing may message an opted-out owner" is most about the turn that opts out."""
    for reply in ({"text": "Renew today", "answered_by": "system", "category": "marketing", "template_name": "renewal_offer"},
                  {"text": "SBI General is ₹14,948.", "answered_by": "simulated"},
                  {"kind": "list", "text": "Prices", "rows": [{"id": "choose:1-X", "title": "Choose"}], "answered_by": "system"}):
        for before in ({}, {"opted_out_at": OPTED_OUT}):
            record = build({"owner_text": "STOP", "before": before, "after": {"opted_out_at": OPTED_OUT},
                            "reminder_probe": {"sent": False, "reason": "Opted out", "messages_added": 0}, "replies": [reply]})
            assert "opt_out" in failed(record), (before, reply)


def test_the_start_turn_is_not_held_to_the_opted_out_rules() -> None:
    """START brings the messages back: after the turn the owner is opted in, so the rules for an opted-out owner do not apply."""
    record = build({"owner_text": "START", "before": {"opted_out_at": OPTED_OUT}, "after": {"opted_out_at": None},
                    "replies": [{"text": "Messages are on again. SBI General is ₹14,948.", "answered_by": "system", "category": "session"}]})
    assert "opt_out" not in failed(record)
