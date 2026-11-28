"""RR-78 (P-08) part 2: the answer library's data files (``app/data/approved_answers/*.json``, ``app.ai.approved``).

One file per common question: identity / "is this a scam", commission, what a lapse means, NCB, IDV, zero dep,
cashless, who handles claims, how to opt out and the grievance route. Each has an id, a version, an approver field
that holds the placeholder "pending compliance review" (never a person's name), English and Hinglish wording, and the
figures it may carry, every one a field of a tool result. Every entry is a draft for the compliance team to review:
nothing in the library calls itself approved.

What is checked here: the files load and are complete; each answer passes ``grounding.verify`` and its own bounds in
both languages, with and without its figures; the examples of each question are read as that topic and nothing
else; the demo-script and smoke messages are not library topics; and the library refuses a file that breaks a rule.

No key, no network.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from app import clock
from app.ai import approved, bounds, claims, grounding
from app.ai.language import detect
from app.ai.tools import ToolBox

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "app" / "data" / "approved_answers"
TOPICS = ("identity", "commission", "lapse", "ncb", "idv", "zero_dep", "cashless", "claims_handler", "opt_out",
          "grievance")
READ_TOOLS = ("get_renewal", "get_quotes", "compare_quotes", "explain_price_change", "explain_term", "get_status")
LIB = approved.library()


def raw(topic: str) -> dict[str, Any]:
    return json.loads((DATA / f"{topic}.json").read_text(encoding="utf-8"))


def tool_calls_for(conn: Any, renewal: dict[str, Any], language: str = "en") -> list[dict[str, Any]]:
    tools = ToolBox(conn, renewal["id"], language=language)
    tools.call("get_renewal")
    for term in ("lapse", "ncb", "idv", "zero_dep"):
        tools.call("explain_term", {"term": term})
    return tools.calls


# ------------------------------------------------------------------ the files


def test_there_is_one_file_per_common_question() -> None:
    assert approved.TOPICS == TOPICS
    assert sorted(p.stem for p in DATA.glob("*.json")) == sorted(TOPICS)
    assert set(LIB) == set(TOPICS)
    assert (DATA / "README.md").is_file()
    assert (ROOT / "docs" / "approved-answers.md").is_file()


@pytest.mark.parametrize("topic", TOPICS)
def test_each_answer_is_a_versioned_draft_pending_compliance_review(topic) -> None:
    data = raw(topic)
    assert set(data) == set(approved.FIELDS), sorted(set(data) ^ set(approved.FIELDS))
    assert data["topic"] == topic
    assert re.fullmatch(r"AA-[A-Z_]+", data["id"]) and data["id"] == "AA-" + topic.upper()
    assert isinstance(data["version"], int) and data["version"] >= 1
    # Never a person's name, and never presented as approved.
    assert data["approver"] == approved.PENDING == "pending compliance review"
    assert data["approved_on"] is None
    assert data["status"] == "draft"
    assert "compliance team" in data["review_note"] and "not approved" in data["review_note"].lower()
    answer = LIB[topic]
    assert (answer.id, answer.version, answer.approver, answer.status) == (data["id"], data["version"], approved.PENDING,
                                                                         "draft")


def test_ids_are_unique() -> None:
    assert len({answer.id for answer in LIB.values()}) == len(TOPICS)


def test_nothing_in_the_library_calls_itself_approved() -> None:
    for topic in TOPICS:
        data = raw(topic)
        for language in ("en", "hinglish"):
            words = data["answer"][language] + " ".join(line[language] for line in data["figure_line"])
            assert "approved by" not in words.lower() and "compliance" not in words.lower(), topic
    for path in [*DATA.glob("*"), ROOT / "docs" / "approved-answers.md"]:
        text = path.read_text(encoding="utf-8").lower()
        assert "pending compliance review" in text or path.suffix == ".json", path
        for claim in ("approved by compliance", "compliance-approved", "compliance approved", "has been approved",
                      "approved by the compliance"):
            assert claim not in text, (path, claim)


@pytest.mark.parametrize("topic", TOPICS)
def test_each_answer_has_english_and_hinglish_wording(topic) -> None:
    data = raw(topic)
    for language in ("en", "hinglish"):
        assert data["answer"][language].strip()
        assert data["asked_as"][language], (topic, language)
        for line in data["figure_line"]:
            assert line[language].strip()


@pytest.mark.parametrize("topic", TOPICS)
def test_every_figure_is_a_field_of_a_tool_result(topic) -> None:
    data = raw(topic)
    for ref in data["figures"]:
        assert ref.split(".")[0].split("(")[0].split("[")[0] in READ_TOOLS, ref
    # A figure line states its figures only by reference, and only the figures the answer lists.
    for line in data["figure_line"]:
        for language in ("en", "hinglish"):
            refs = re.findall(r"\{\{\s*(.*?)\s*\}\}", line[language])
            assert refs, (topic, language)
            assert set(refs) <= set(data["figures"]), (topic, set(refs) - set(data["figures"]))
            assert not re.search(r"\d", re.sub(r"\{\{.*?\}\}", "", line[language])), (topic, language)
    # The answer itself carries no figure of its own: every figure comes from a tool.
    for language in ("en", "hinglish"):
        assert not re.search(r"\d", data["answer"][language]), (topic, language)


KB_TERMS = {"lapse": "lapse", "ncb": "ncb", "idv": "idv", "zero_dep": "zero_dep", "cashless": "cashless_garage"}


@pytest.mark.parametrize("topic", TOPICS)
def test_a_definition_is_the_reviewed_kb_note_not_a_second_copy(topic) -> None:
    """RR-93 decision: the definitions are the notes in app/data/kb, one text per term to review. An answer about a
    term starts with that note, word for word, and adds only its own sentences; the note's digest is stored with the
    answer's version, so a change to the note cannot change an answer without a new version."""
    from app.ai import kb

    data = raw(topic)
    if topic not in KB_TERMS:
        assert data["kb_note"] is None
        assert LIB[topic].answer == data["answer"]
        return
    assert data["kb_note"]["term"] == KB_TERMS[topic]
    note = kb.load_note(KB_TERMS[topic])
    for language in ("en", "hinglish"):
        assert LIB[topic].answer[language] == f"{note[language]} {data['answer'][language]}"
        assert note[language] not in data["answer"][language]


def test_no_price_fee_or_commercial_term_is_written_in_the_library() -> None:
    for path in DATA.glob("*"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"₹|\brs\.?\s*\d|\binr\b|\bfee\b|\bsubscription\b|\bper month\b", text, re.I), path


# ------------------------------------------------------------------ the wording passes every check


@pytest.mark.parametrize("language", ["en", "hinglish"])
@pytest.mark.parametrize("topic", TOPICS)
def test_each_answer_passes_grounding_and_its_own_bounds_with_its_figures(conn, make_renewal, topic, language) -> None:
    renewal = make_renewal(state="quotes_shown")
    calls = tool_calls_for(conn, renewal, language)
    text, sources = approved.answer_text(LIB[topic], language, calls, today=clock.now())
    assert "{{" not in text and "}}" not in text and "{partner}" not in text
    verdict = grounding.verify(text, grounding.build_ledger(calls, today=clock.now()), language=language)
    assert verdict.ok, (topic, language, verdict.reason, verdict.notes, verdict.banned)
    assert detect(text) == language, (topic, language, text)
    allowed = approved.allowed_figures(LIB[topic], calls, today=clock.now(), language=language)
    inside = bounds.check(LIB[topic].bounds, text, language=language, allowed_figures=allowed,
                          allowed_contacts=approved.allowed_contacts(LIB[topic]))
    assert inside.ok, (topic, language, inside.problems)
    if LIB[topic].figure_line:
        assert re.search(r"\d", text), (topic, language, text)  # the owner's own figure is there
        assert sources, topic


@pytest.mark.parametrize("language", ["en", "hinglish"])
@pytest.mark.parametrize("topic", TOPICS)
def test_each_answer_stands_without_its_figures(topic, language) -> None:
    text, sources = approved.answer_text(LIB[topic], language, [], today=clock.now())
    assert not re.search(r"\d", text), (topic, text)
    assert sources == []
    verdict = grounding.verify(text, grounding.build_ledger([]), language=language)
    assert verdict.ok, (topic, language, verdict.reason, verdict.notes, verdict.banned)
    assert detect(text) == language
    assert bounds.check(LIB[topic].bounds, text, language=language,
                        allowed_contacts=approved.allowed_contacts(LIB[topic])).ok


def test_the_partner_is_named_from_the_settings_never_written_in_the_data() -> None:
    from app.config import get_settings

    partner = get_settings().partner_name
    for topic in TOPICS:
        data = raw(topic)
        assert partner not in json.dumps(data, ensure_ascii=False), topic
    text, _ = approved.answer_text(LIB["claims_handler"], "en", [], today=clock.now())
    assert partner in text


# ------------------------------------------------------------------ the partner's own grievance contact


def test_only_the_grievance_answer_carries_a_contact_line() -> None:
    for topic in TOPICS:
        data = raw(topic)
        if topic == "grievance":
            assert data["version"] >= 2  # the contact line is a change of wording: a new version
            for language in ("en", "hinglish"):
                assert data["answer"][language].count("{contact_line}") == 1
                assert "{grievance_contact}" in data["contact_line"][language]
        else:
            assert data["contact_line"] is None
            assert approved.allowed_contacts(LIB[topic]) == frozenset()


@pytest.mark.parametrize("language", ["en", "hinglish"])
def test_the_grievance_answer_names_the_partners_contact_before_the_ombudsman(language) -> None:
    contact = approved.grievance_contact()
    assert contact == approved.DEMO_GRIEVANCE_CONTACT and contact.endswith("@example.com")  # synthetic stand-in
    text, _ = approved.answer_text(LIB["grievance"], language, [], today=clock.now())
    assert "{" not in text and "  " not in text
    assert contact in text
    assert text.index(contact) < text.index("Insurance Ombudsman")  # the Ombudsman stays the escalation after it
    assert approved.allowed_contacts(LIB["grievance"]) == frozenset({contact})
    verdict = grounding.verify(text, grounding.build_ledger([]), language=language)
    assert verdict.ok and detect(text) == language
    assert contact not in json.dumps(raw("grievance"))  # configured, never written in the data


def test_outside_a_demo_run_no_stand_in_contact_is_given(monkeypatch) -> None:
    """Gate finding 3: the example.com stand-in is for the demo partner only. A deployment with its own partner name
    and no configured contact gets no contact sentence, and a reply that gives the stand-in is not 'known'."""
    monkeypatch.setenv("RENEWALS_PARTNER_NAME", "Sample Broking Co")
    assert approved.grievance_contact() is None
    assert approved.allowed_contacts(LIB["grievance"]) == frozenset()
    for language in ("en", "hinglish"):
        text, _ = approved.answer_text(LIB["grievance"], language, [], today=clock.now())
        assert "@" not in text and "example.com" not in text and "Insurance Ombudsman" in text
        assert "Sample Broking Co" in text
    reply = "A complaint goes to the insurer's grievance process; you can also write to grievance@example.com."
    assert "contact" in {p.split(":")[0] for p in approved.inside(LIB["grievance"], reply, "en", []).problems}


def test_the_contact_comes_from_the_configured_partner_field(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.config import get_settings

    real = get_settings()
    configured = SimpleNamespace(partner_name=real.partner_name, partner_grievance_contact="complaints@example.com")
    monkeypatch.setattr(approved, "get_settings", lambda: configured)
    text, _ = approved.answer_text(LIB["grievance"], "en", [], today=clock.now())
    assert "complaints@example.com" in text and approved.DEMO_GRIEVANCE_CONTACT not in text
    assert approved.allowed_contacts(LIB["grievance"]) == frozenset({"complaints@example.com"})


@pytest.mark.parametrize("value", ["", "   ", "+91 00000 00199"])
def test_no_usable_contact_leaves_the_line_out(monkeypatch, value) -> None:
    """Empty: nothing configured. A phone number: grounding has no tool result for it, so the line fails closed."""
    from types import SimpleNamespace

    from app.config import get_settings

    configured = SimpleNamespace(partner_name=get_settings().partner_name, partner_grievance_contact=value)
    monkeypatch.setattr(approved, "get_settings", lambda: configured)
    for language in ("en", "hinglish"):
        text, _ = approved.answer_text(LIB["grievance"], language, [], today=clock.now())
        assert "{" not in text and "  " not in text and "@" not in text and "00199" not in text
        assert "Insurance Ombudsman" in text
        assert grounding.verify(text, grounding.build_ledger([]), language=language).ok


def test_allowed_figures_come_from_this_turns_tool_results_only(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    calls = tool_calls_for(conn, renewal)
    figures = approved.allowed_figures(LIB["ncb"], calls, today=clock.now())
    renewal_facts = next(call["result"] for call in calls if call["name"] == "get_renewal")
    assert str(renewal_facts["ncb_percent_now"]) in figures and str(renewal_facts["ncb_percent_at_renewal"]) in figures
    assert approved.allowed_figures(LIB["ncb"], [], today=clock.now()) == frozenset()
    assert approved.allowed_figures(LIB["commission"], calls, today=clock.now()) == frozenset()


def test_a_figure_line_that_cannot_be_filled_is_left_out(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    calls = [call for call in tool_calls_for(conn, renewal) if call["name"] != "get_renewal"]
    calls = [call for call in calls if call["input"] != {"term": "ncb"}]
    text, _ = approved.answer_text(LIB["ncb"], "en", calls, today=clock.now())
    assert text == approved.answer_text(LIB["ncb"], "en", [], today=clock.now())[0]
    assert claims.has_references(LIB["ncb"].figure_line[0]["en"])


# ------------------------------------------------------------------ which questions are library topics


@pytest.mark.parametrize("topic", TOPICS)
def test_the_examples_of_each_question_are_read_as_that_topic(topic) -> None:
    data = raw(topic)
    for language in ("en", "hinglish"):
        for words in data["asked_as"][language]:
            assert approved.read_topic(words) == topic, (topic, words)
            # The opt-out answer is kept for review but never bounds a reply (orchestrator, 28 Nov 2026).
            assert approved.topic_for(words) == (None if topic == "opt_out" else topic), (topic, words)


def test_the_high_risk_topics_take_the_library_wording_only(conn, make_renewal) -> None:
    """Gate round 5: on identity, lapse, claims and IDV no free model text is kept; gate round 6 adds grievance and
    commission, gate round 7 NCB and cashless, gate round 8 zero dep. Any reply but the library's own answer is outside the bounds, however harmless; the library answer
    itself (with the owner's figure) is inside."""
    assert approved.FIXED == ("identity", "lapse", "claims_handler", "idv", "grievance", "commission", "ncb",
                              "cashless", "zero_dep")
    assert set(approved.FIXED) <= set(approved.BOUNDED)
    renewal = make_renewal(state="quotes_shown")
    calls = tool_calls_for(conn, renewal)
    harmless = {"identity": "I'm Ria, an automated assistant, not a person.",
                "lapse": "A lapsed policy has ended, so the car is not insured.",
                "claims_handler": "The insurer that issues your policy decides your claim.",
                "idv": "IDV is the insured value of your car.",
                "grievance": "A complaint about a claim goes to the insurer, through the grievance process.",
                "commission": "Commission plays no part in what I show you: the price card follows a fixed rule.",
                "ncb": "The No Claim Bonus is a discount on the own-damage part of your premium.",
                "cashless": "At a cashless garage in the insurer's network the insurer pays for an approved claim.",
                "zero_dep": "Zero dep is an add-on: the depreciation on replaced parts is not cut from a claim."}
    for topic in approved.FIXED:
        verdict = approved.inside(LIB[topic], harmless[topic], "en", calls, today=clock.now())
        assert not verdict.ok and verdict.problems[0].startswith("fixed:"), (topic, verdict.problems)
        for language in ("en", "hinglish"):
            own, _ = approved.answer_text(LIB[topic], language, calls, today=clock.now())
            assert approved.inside(LIB[topic], own, language, calls, today=clock.now()).ok, (topic, language)
    for topic in set(approved.BOUNDED) - set(approved.FIXED):
        text, _ = approved.answer_text(LIB[topic], "en", calls, today=clock.now())
        assert approved.inside(LIB[topic], text, "en", calls, today=clock.now()).ok, topic


def test_the_opt_out_topic_is_never_bounded() -> None:
    """Consent and opt-out paths stay untouched, as in RR-93: the library holds the opt-out answer as a draft for the
    compliance team, and no model reply to an opt-out question is ever checked or replaced."""
    assert approved.NOT_BOUNDED == ("opt_out",)
    assert approved.BOUNDED == tuple(topic for topic in TOPICS if topic != "opt_out")
    assert "opt_out" in LIB and LIB["opt_out"].status == "draft"
    for words in ("how do I stop these messages?", "how can I opt out?", "how do I unsubscribe?",
                  "messages band kaise karein?", "opt out kaise karte hain?", "what happens if I opt out?"):
        assert approved.topic_for(words) is None, words
    # Asked together with another topic, the message is not a library topic either: nothing near opt-out is bounded.
    assert approved.topic_for("how does NCB work? and how do I opt out?") is None


# What the router and the engine handle, the demo script, the live smoke prompts, two topics at once and messages
# near a person: none of these is a library topic, so the model's reply to them is never touched by the library.
NOT_A_TOPIC = [
    "why is SBI General cheaper, what do I lose?",
    "which one should I take?",
    "I have paid",
    "premium itna zyada kyun hai is baar?",
    "My car loan is closed, please remove the bank's name from the policy.",
    "Why is it costlier than last year?",
    "Can you give a discount?",
    "Can I keep my current insurer?",
    "I only want third party",
    "The dealer quoted me less than this",
    "I had a claim last month",
    "premium itna zyada kyun hai is baar? aur zero dep kya hota hai?",
    "sabse sasta kaunsa hai?",
    "My loan is closed, please remove the bank's name from the policy",
    "kya discount mil sakta hai?",
    "I'll take SBI General",
    "show me Tata AIG",
    "ok show me all insurers",
    "What will the weather be like in Delhi this weekend?",
    "what is the claim settlement ratio of SBI General?",
    "how much is zero dep with Tata AIG?",
    "what is my NCB and my IDV?",
    "does a claim reduce my NCB? and is zero dep worth it?",
    "Is this a scam? I want to talk to a person",
    "talk to a person about my claim",
    "STOP",
    "stop sending me messages",
    "is my NCB 25%?",
    # a question about a quote, an option or a price change is answered from the quotes, not by a definition
    "does the cheapest quote include zero dep?",
    "which quote has the best IDV?",
    "why did my premium go up, did I lose my NCB?",
    "is my premium higher because of the NCB?",
    "which option has cashless?",
    "does the second option include zero dep?",
    "my price went up, is that the NCB?",
    "is zero dep in my quote?",
    "does the top one include zero dep?",
    "does the top-ranked one include zero dep?",
    "which insurer is cashless at my dealer?",
    "which one has the best IDV?",
    "compare the quotes for zero dep",
    "hi",
    "thanks",
    "",
]


@pytest.mark.parametrize("words", NOT_A_TOPIC)
def test_other_messages_are_not_library_topics(words) -> None:
    assert approved.topic_for(words) is None, words


# Plain library questions that use "which", "best" or "compare" without naming a quote or option: still topics.
IS_A_TOPIC = [
    ("which garages are cashless?", "cashless"),
    ("which garages take cashless?", "cashless"),
    ("which is the grievance route?", "grievance"),
    ("what's the best way to complain?", "grievance"),
    ("how do I compare IDV?", "idv"),
    ("which company are you from?", "identity"),
    ("does my NCB survive a claim?", "ncb"),
    ("does my policy have zero dep?", "zero_dep"),
    ("is zero dep included for my car?", "zero_dep"),
]


@pytest.mark.parametrize("words,topic", IS_A_TOPIC)
def test_plain_library_questions_with_which_or_best_are_still_topics(words, topic) -> None:
    assert approved.topic_for(words) == topic, words


def test_a_note_from_a_person_means_no_library_topic() -> None:
    assert approved.topic_for("how does NCB work?") == "ncb"
    assert approved.topic_for("how does NCB work?", operator_note="I will call you") is None


# ------------------------------------------------------------------ the library refuses a broken file


def _write_library(tmp_path: Path, change: Any, topic_changed: str = "ncb") -> Path:
    for topic in TOPICS:
        data = raw(topic)
        if topic == topic_changed:
            change(data)
        (tmp_path / f"{topic}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("change,why", [
    (lambda d: d.update(approver="A. Person"), "approver"),
    (lambda d: d.update(status="approved"), "status"),
    (lambda d: d.update(approved_on="2026-11-28"), "approved_on"),
    (lambda d: d.update(version=0), "version"),
    (lambda d: d.update(id="NCB"), "id"),
    (lambda d: d["answer"].pop("hinglish"), "hinglish"),
    (lambda d: d["figures"].append("send_payment_link.amount"), "figure"),
    (lambda d: d["answer"].update(en=d["answer"]["en"] + " It is 50% at most."), "figure"),
    (lambda d: d.update(extra=True), "field"),
    (lambda d: d["figure_line"][0].update(en="Your bonus is {{get_quotes.quotes[SBI General].premium}}."), "figure"),
    (lambda d: d["kb_note"].update(sha256="0" * 64), "kb_note"),
    (lambda d: d["kb_note"].update(term="weather"), "kb_note"),
    (lambda d: d.update(kb_note="ncb"), "kb_note"),
    (lambda d: d.update(contact_line={"en": "Write to us.", "hinglish": "Likhiye."}), "contact_line"),
    (lambda d: d.update(contact_line="Write to {grievance_contact}."), "contact_line"),
])
def test_a_file_that_breaks_a_rule_is_refused(tmp_path, change, why) -> None:
    folder = _write_library(tmp_path, change)
    with pytest.raises(approved.LibraryError) as error:
        approved.load(folder)
    assert why in str(error.value).lower()


@pytest.mark.parametrize("change", [
    lambda d: d["answer"].update(en=d["answer"]["en"].replace("{contact_line}", "")),
    lambda d: d["contact_line"].update(hinglish="Grievance desk ko likhiye."),
])
def test_a_grievance_contact_line_that_breaks_a_rule_is_refused(tmp_path, change) -> None:
    folder = _write_library(tmp_path, change, "grievance")
    with pytest.raises(approved.LibraryError) as error:
        approved.load(folder)
    assert "contact_line" in str(error.value)


def test_a_missing_or_extra_file_is_refused(tmp_path) -> None:
    folder = _write_library(tmp_path, lambda d: None)
    assert set(approved.load(folder)) == set(TOPICS)
    (folder / "weather.json").write_text(json.dumps(copy.deepcopy(raw("ncb")) | {"topic": "weather"}), encoding="utf-8")
    with pytest.raises(approved.LibraryError):
        approved.load(folder)
    (folder / "weather.json").unlink()
    (folder / "ncb.json").unlink()
    with pytest.raises(approved.LibraryError):
        approved.load(folder)
