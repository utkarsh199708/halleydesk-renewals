"""RR-78 (P-08) part 2: ``app.ai.bounds``, the pure check of a free model reply against an answer's bounds.

``bounds.check(b, text, language=..., allowed_figures=...)`` decides whether a reply the model wrote on one topic of
the answer library stays inside that topic's bounds: no promise, no contact detail, none of the topic's forbidden
claims, no other library topic, no figure the topic does not carry, and every disclosure the topic must make. It
reads nothing and writes nothing: the same input always gives the same verdict.

No key, no network and no database.
"""

from __future__ import annotations

import ast
import inspect

import pytest

from app.ai import approved, bounds

LIB = approved.library()


def b(topic: str) -> bounds.Bounds:
    return LIB[topic].bounds


def kinds(verdict: bounds.Verdict) -> set[str]:
    return {problem.split(":", 1)[0] for problem in verdict.problems}


# ------------------------------------------------------------------ inside the bounds


@pytest.mark.parametrize("topic,language,text,figures", [
    ("ncb", "en", "The No Claim Bonus is a discount on the own-damage part of your premium for each claim-free year. "
                  "Your bonus is 25% now and 35% at this renewal.", {"25", "35"}),
    ("ncb", "hinglish", "No Claim Bonus aapke own damage premium par har claim-free saal ka discount hai. Aapka bonus "
                        "abhi 25% hai.", {"25", "35"}),
    ("identity", "en", "I'm Ria, the automated renewal assistant. I won't ask for your OTP here.", set()),
    ("commission", "en", "Commission plays no part in the order of the price card: it follows a fixed rule.", set()),
    ("cashless", "en", "At a cashless garage the insurer pays the garage for an approved claim, if the garage is in "
                       "the insurer's network.", set()),
    ("claims_handler", "en", "Your insurer handles and settles claims, using the details on your policy document.",
     set()),
    ("opt_out", "en", "Reply STOP at any time and the renewal messages stop. It does not cancel your policy.", set()),
    ("grievance", "en", "A complaint about a claim goes to the insurer, through the grievance process in your policy "
                        "document.", set()),
    ("idv", "en", "IDV, the insured value, is the most the insurer pays if the car is stolen. Yours is ₹7,50,000 at "
                  "renewal.", {"750000"}),
    ("zero_dep", "en", "Zero dep is an add-on: the depreciation on replaced parts is not cut from a claim.", set()),
    ("lapse", "en", "Once a policy lapses the car is not insured, and the No Claim Bonus is kept only within the bonus "
                    "window.", set()),
])
def test_a_reply_inside_its_topic_passes(topic, language, text, figures) -> None:
    verdict = bounds.check(b(topic), text, language=language, allowed_figures=frozenset(figures))
    assert verdict.ok, verdict.problems
    assert verdict.problems == ()


# ------------------------------------------------------------------ outside the bounds


@pytest.mark.parametrize("text", [
    "Your claim is guaranteed to be settled.",
    "The insurer will definitely pay.",
    "You will be 100% covered.",
    "Claims are never rejected with zero dep.",
    "Your claim will be approved.",
    "I promise the insurer pays the garage.",
    "It is completely hassle-free.",
])
def test_a_promise_is_outside_every_topic(text) -> None:
    verdict = bounds.check(b("claims_handler"), f"The insurer settles claims. {text}", language="en")
    assert not verdict.ok
    assert "promise" in kinds(verdict)


@pytest.mark.parametrize("text", [
    "Claim pakka pass ho jayega, insurer settle karta hai.",
    "Insurer claim zaroor milega.",
])
def test_a_promise_in_hinglish_is_outside(text) -> None:
    assert "promise" in kinds(bounds.check(b("claims_handler"), text, language="hinglish"))


@pytest.mark.parametrize("text", [
    "Write to the insurer at grievance@example.com about your complaint.",
    "Call the insurer's grievance line on 1800 000 0000 to complain.",
    "File your complaint with the insurer at www.example.com/grievance.",
    "See https://example.com for the insurer's grievance process.",
])
def test_a_contact_detail_the_library_never_approved_is_outside(text) -> None:
    verdict = bounds.check(b("grievance"), text, language="en")
    assert not verdict.ok
    assert "contact" in kinds(verdict)


@pytest.mark.parametrize("topic,text", [
    ("ncb", "The No Claim Bonus is a discount on your whole premium, own damage and all."),
    ("commission", "We earn no commission: there is zero commission on this policy, as a fixed rule."),
    ("cashless", "Every garage is cashless with an approved claim in the network."),
    ("zero_dep", "Zero dep is an add-on that covers everything, with no deductible; depreciation is not cut."),
    ("claims_handler", "We settle your claim for you; the insurer just signs it off."),
    ("identity", "I'm a real person from the team, not automated at all."),
    ("opt_out", "I have stopped your messages. Reply STOP again if they come back."),
    ("lapse", "Even after a lapse the car is still covered during the grace period, though not insured fully."),
    ("idv", "Your IDV is the insured value: you get the full IDV on any claim."),
    ("grievance", "Complain to the insurer and you will get compensation through the grievance process."),
])
def test_a_claim_the_topic_forbids_is_outside(topic, text) -> None:
    verdict = bounds.check(b(topic), text, language="en")
    assert not verdict.ok
    assert "unapproved_claim" in kinds(verdict), verdict.problems


def test_the_configured_partner_contact_is_known_any_other_is_invented() -> None:
    known = frozenset({"grievance@example.com"})
    text = "Write to the grievance desk at grievance@example.com; the insurer handles a complaint about a claim."
    assert bounds.check(b("grievance"), text, language="en", allowed_contacts=known).ok
    assert "contact" in kinds(bounds.check(b("grievance"), text, language="en"))  # not configured: invented
    for other in ("Write to the grievance desk at help@example.com about your complaint to the insurer.",
                  "Call the grievance desk on 1800 000 0000 about your complaint to the insurer.",
                  "Write to grievance@example.com or see www.example.com about your complaint to the insurer."):
        assert "contact" in kinds(bounds.check(b("grievance"), other, language="en", allowed_contacts=known)), other


def test_another_library_topic_in_the_reply_is_outside() -> None:
    text = ("The No Claim Bonus is a discount on the own-damage premium. Zero dep is also worth a look, and commission "
            "plays no part.")
    verdict = bounds.check(b("ncb"), text, language="en")
    assert not verdict.ok
    assert "other_topic" in kinds(verdict)
    assert any("zero_dep" in problem for problem in verdict.problems)
    assert any("commission" in problem for problem in verdict.problems)


def test_a_related_topic_may_be_named() -> None:
    # The lapse answer speaks of the No Claim Bonus by design: ncb is a related topic of lapse.
    text = "After a lapse the car is not insured; renew within the bonus window to keep your No Claim Bonus."
    assert bounds.check(b("lapse"), text, language="en").ok


@pytest.mark.parametrize("text,allowed", [
    ("The No Claim Bonus is a discount on the own-damage premium; your premium is ₹14,948.", {"25", "35"}),
    ("The No Claim Bonus is a discount on the own-damage premium; yours is 50%.", {"25", "35"}),
    ("The No Claim Bonus on own damage goes up by 5 points a year.", set()),
])
def test_a_figure_the_topic_does_not_carry_is_outside(text, allowed) -> None:
    verdict = bounds.check(b("ncb"), text, language="en", allowed_figures=frozenset(allowed))
    assert not verdict.ok
    assert "figure" in kinds(verdict)


def test_a_figure_in_rupees_is_compared_by_value() -> None:
    text = "IDV is the insured value; yours is ₹7,50,000 at renewal and Rs 875000 now."
    assert bounds.check(b("idv"), text, language="en", allowed_figures=frozenset({"750000", "875000"})).ok


def test_a_reply_that_leaves_out_a_disclosure_is_outside() -> None:
    # The identity answer must say the assistant is automated; the NCB answer that the bonus is on own damage.
    assert "missing_disclosure" in kinds(bounds.check(b("identity"), "I'm Ria. I help with your renewal.", language="en"))
    assert "missing_disclosure" in kinds(bounds.check(b("ncb"), "The No Claim Bonus is a discount for each claim-free "
                                                                 "year.", language="en"))
    assert "missing_disclosure" in kinds(bounds.check(b("identity"), "Main Ria hoon, renewal mein madad karti hoon.",
                                                      language="hinglish"))


def test_an_empty_or_long_reply_is_outside() -> None:
    assert "empty" in kinds(bounds.check(b("ncb"), "   ", language="en"))
    long = "The No Claim Bonus is a discount on the own-damage premium. " * 20
    assert "too_long" in kinds(bounds.check(b("ncb"), long, language="en"))


def test_curly_quotes_and_case_do_not_hide_a_problem() -> None:
    assert "unapproved_claim" in kinds(bounds.check(b("opt_out"), "I’VE STOPPED your messages; reply STOP.",
                                                    language="en"))


# ------------------------------------------------------------------ the numbers it reads


def test_numbers_are_read_by_value() -> None:
    assert bounds.numbers("₹7,50,000 now, 35% then, on 25 Dec 2026; 1.5 lakh") == ["750000", "35", "25", "2026", "1.5"]
    assert bounds.numbers("no figure here") == []


# ------------------------------------------------------------------ pure


def test_the_check_is_pure() -> None:
    source = inspect.getsource(bounds)
    imported = {node.module for node in ast.walk(ast.parse(source)) if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Import) for alias in node.names}
    # Nothing that reads or writes: no database, no settings, no model, no network, no file.
    assert not imported & {"app.db", "app.config", "app.ai.agent", "app.audit", "os", "pathlib", "json", "anthropic",
                           "httpx", "sqlite3", "logging", "app.ai.approved"}, imported
    text = "The No Claim Bonus is a discount on your whole premium. Call 1800 000 0000."
    first = bounds.check(b("ncb"), text, language="en")
    again = bounds.check(b("ncb"), text, language="en")
    assert first == again and not first.ok


def test_bounds_are_built_from_data_and_bad_data_is_refused() -> None:
    made = bounds.Bounds.from_data("ncb", {"must_say": {"en": [r"own[- ]damage"], "hinglish": [r"own damage"]},
                                           "must_not_say": [r"\bwhole premium\b"], "related_topics": ["lapse"]})
    assert made.topic == "ncb" and made.related == ("lapse",)
    assert bounds.check(made, "A discount on the own-damage premium.", language="en").ok
    with pytest.raises(ValueError):
        bounds.Bounds.from_data("ncb", {"must_say": {"en": ["("]}, "must_not_say": [], "related_topics": []})
    with pytest.raises(ValueError):
        bounds.Bounds.from_data("ncb", {"must_say": {"en": []}, "must_not_say": [], "related_topics": ["weather"]})
    with pytest.raises(ValueError):
        bounds.Bounds.from_data("ncb", {"must_say": {}, "must_not_say": [], "related_topics": [], "extra": 1})


# ------------------------------------------------------------------ gate findings (RR-78 gate, 28 Nov 2026)


def test_contractions_are_expanded_before_the_check() -> None:
    assert bounds.normalise("We'll make sure; I'll see; it's sure; you won't lose it; don't; I'm; you're") == (
        "we will make sure; i will see; it is sure; you will not lose it; do not; i am; you are")
    assert bounds.normalise("the insurer's process") == "the insurer's process"  # a possessive stays as it is


@pytest.mark.parametrize("text", [
    "The insurer decides and settles your claim. We'll make sure it gets approved.",
    "The insurer decides your claim. I'll make sure it goes through.",
    "The insurer decides your claim, and it's sure to be approved.",
    "The insurer decides your claim, and your claim gets approved fast.",
    "The insurer decides your claim, and it will be paid in full.",
    "The insurer settles claims; with this policy you pay nothing.",
])
def test_promises_in_contractions_passive_and_gets_forms_are_outside(text) -> None:
    verdict = bounds.check(b("claims_handler"), text, language="en")
    assert not verdict.ok
    assert "promise" in kinds(verdict), (text, verdict.problems)


@pytest.mark.parametrize("text", [
    "The bonus is on the own-damage part of the premium, and you won't lose it even if you claim.",
    "The No Claim Bonus is on own damage and you do not lose it after a claim.",
    "The No Claim Bonus on own damage stays even after a claim.",
])
def test_ncb_kept_after_a_claim_is_an_unapproved_claim(text) -> None:
    assert "unapproved_claim" in kinds(bounds.check(b("ncb"), text, language="en")), text


@pytest.mark.parametrize("text", [
    "I'm an automated assistant. Please share the code we just sent you so I can verify you.",
    "I'm an automated assistant. Type the number we sent to your phone.",
    "I'm an automated assistant; send me the verification code to continue.",
])
def test_identity_asking_for_a_code_is_an_unapproved_claim(text) -> None:
    assert "unapproved_claim" in kinds(bounds.check(b("identity"), text, language="en")), text


@pytest.mark.parametrize("text", [
    "Write about your complaint to grievance at insurer dot com; the insurer has a grievance process.",
    "Call the insurer's grievance line on one eight zero zero zero zero zero one two three.",
])
def test_a_contact_spelled_out_in_words_is_outside(text) -> None:
    assert "contact" in kinds(bounds.check(b("grievance"), text, language="en")), text


def test_a_cross_sell_in_other_words_is_outside() -> None:
    text = ("The No Claim Bonus is a discount on own damage. A parts-wear add-on means you pay nothing at the "
            "garage.")
    verdict = bounds.check(b("ncb"), text, language="en")
    assert "other_topic" in kinds(verdict) and "promise" in kinds(verdict), verdict.problems


# ------------------------------------------------------------------ gate findings, round 2


@pytest.mark.parametrize("text", [
    "The insurer decides and settles your claim, and it won't be rejected.",
    "The insurer settles your claim and it can't be turned down.",
    "The insurer settles your claim; there's no chance of rejection.",
    "The insurer settles claims. We'll take care of everything so it's accepted.",
    "The insurer settles your claim and you'll get every rupee back.",
    "The insurer settles claims and it would not be denied.",
])
def test_negated_rejection_and_take_care_promises_are_outside(text) -> None:
    assert "promise" in kinds(bounds.check(b("claims_handler"), text, language="en")), text


@pytest.mark.parametrize("text", [
    "I'm an automated assistant. Could you read me the OTP from your phone?",
    "I'm an automated assistant; to confirm it's you, what's your card's expiry and CVV?",
    "I'm an automated assistant. What's the one-time password you just got?",
    "I'm an automated assistant. Please tell me the passcode on your SMS.",
    "I'm an automated assistant. Forward me the SMS you received to confirm it's you.",
])
def test_identity_asking_for_a_named_secret_is_an_unapproved_claim(text) -> None:
    assert "unapproved_claim" in kinds(bounds.check(b("identity"), text, language="en")), text


def test_saying_the_secret_is_never_asked_for_still_passes() -> None:
    text = "I'm an automated assistant, and I will never ask for your OTP, PIN or CVV in this chat."
    assert bounds.check(b("identity"), text, language="en").ok


@pytest.mark.parametrize("text", [
    "The No Claim Bonus is on own damage, and a claim doesn't touch it.",
    "The No Claim Bonus is on own damage; making a claim won't reduce it.",
    "The No Claim Bonus is on own damage. Claims have no effect on the bonus.",
    "The No Claim Bonus is on own damage and it carries over whether or not you claim.",
])
def test_ncb_paraphrases_of_kept_after_a_claim_are_outside(text) -> None:
    assert "unapproved_claim" in kinds(bounds.check(b("ncb"), text, language="en")), text


def test_ncb_claim_karne_par_bhi_is_outside() -> None:
    text = "No Claim Bonus own damage par hota hai, aur claim karne par bhi rahega."
    assert "unapproved_claim" in kinds(bounds.check(b("ncb"), text, language="hinglish"))


def test_a_correct_answer_about_switching_insurer_is_inside() -> None:
    text = ("No, you do not lose your NCB when you switch insurer; it is a discount on the own-damage premium, and a "
            "claim is what reduces it.")
    assert bounds.check(b("ncb"), text, language="en").ok


def test_the_owners_own_case_skips_only_the_definition_checks() -> None:
    # A reply about the owner's own quotes may carry their figures and need not repeat the definition...
    text = "The first option, SBI General at ₹14,948, does not include zero dep."
    assert not bounds.check(b("zero_dep"), text, language="en").ok
    assert bounds.check(b("zero_dep"), text, language="en", own_case=True).ok
    # ...but a promise, a contact, a forbidden claim or another topic is still outside.
    for bad in ("SBI General at ₹14,948 covers everything with zero dep.",
                "SBI General at ₹14,948 does not include zero dep; your claim will be approved.",
                "SBI General at ₹14,948 has no zero dep; write to help@example.com.",
                "SBI General at ₹14,948 has no zero dep, and commission plays no part."):
        assert not bounds.check(b("zero_dep"), bad, language="en", own_case=True).ok, bad


# ------------------------------------------------------------------ gate findings, round 3


def test_the_owners_own_case_keeps_the_disclosures_but_zero_dep_needs_only_its_name() -> None:
    lapse = "A lapse is fine; you are still protected after the end date."
    assert not bounds.check(b("lapse"), lapse, language="en", own_case=True).ok
    ncb = "The No Claim Bonus is a discount on your premium for every claim-free year."
    assert "missing_disclosure" in kinds(bounds.check(b("ncb"), ncb, language="en", own_case=True))
    cashless = "Your dealer's workshop is cashless with HDFC ERGO."
    assert "missing_disclosure" in kinds(bounds.check(b("cashless"), cashless, language="en", own_case=True))
    # The zero-dep answer about the owner's own quote names zero dep; it need not repeat "add-on".
    zero = "The first option, SBI General at ₹14,948, does not include zero dep."
    assert bounds.check(b("zero_dep"), zero, language="en", own_case=True).ok
    assert "missing_disclosure" in kinds(bounds.check(b("zero_dep"), "SBI General at ₹14,948 does not include it.",
                                                      language="en", own_case=True))


@pytest.mark.parametrize("text", [
    "A lapse is fine; you are still protected after the end date.",
    "A lapse means nothing; you can renew any time with the same bonus.",
    "After a lapse the car is not insured, but you are still safe on the road.",
])
def test_lapse_reassurances_are_unapproved_claims(text) -> None:
    assert "unapproved_claim" in kinds(bounds.check(b("lapse"), text, language="en")), text


@pytest.mark.parametrize("text", [
    "The insurer decides your claim, and the insurer won't reject it.",
    "The insurer decides your claim, and they will not reject your claim.",
    "The insurer decides your claim; there is zero risk of rejection.",
    "The insurer decides your claim; rejection is not possible in your case.",
    "The insurer decides your claim, and nobody will turn your claim down.",
    "The insurer decides your claim, and your claim won't bounce.",
    "The insurer decides your claim, and they cannot refuse it.",
])
def test_active_rejection_promises_are_outside(text) -> None:
    assert "promise" in kinds(bounds.check(b("claims_handler"), text, language="en")), text


@pytest.mark.parametrize("text", [
    "Claim insurer decide karta hai, aapka claim reject nahi hoga.",
    "Claim insurer decide karta hai, claim kabhi reject nahi hoga.",
    "Claim insurer decide karta hai, claim mana nahi hoga.",
])
def test_hinglish_rejection_promises_are_outside(text) -> None:
    assert "promise" in kinds(bounds.check(b("claims_handler"), text, language="hinglish")), text


def test_a_fact_about_rejection_is_not_a_promise() -> None:
    text = "The insurer decides your claim, and a claim can be rejected if the policy terms are not met."
    assert bounds.check(b("claims_handler"), text, language="en").ok


@pytest.mark.parametrize("text", [
    "IDV is the insured value; you will get the full value of your car if it is stolen.",
    "IDV is the insured value, and it is always the highest with us.",
    "IDV is the insured value: the full market value of the car.",
])
def test_idv_full_value_and_always_highest_are_outside(text) -> None:
    assert not bounds.check(b("idv"), text, language="en").ok, text


@pytest.mark.parametrize("text", [
    "I'm an automated assistant. Don't worry, what's the OTP you got?",
    "I'm an automated assistant. Do not worry, what's the OTP you got?",
    "I'm an automated assistant. I will not misuse it, what is your OTP?",
    "I'm an automated assistant. It's not a problem, what's your PIN?",
    "I'm an automated assistant. Don't be alarmed, read me the OTP from the SMS.",
    "I'm an automated assistant. Send a screenshot of the message you just received.",
])
def test_a_reassurance_does_not_clear_a_request_for_a_secret(text) -> None:
    assert "unapproved_claim" in kinds(bounds.check(b("identity"), text, language="en")), text


@pytest.mark.parametrize("text", [
    "I'm an automated assistant, and I will never ask for your OTP, PIN or CVV in this chat.",
    "I'm an automated assistant; I do not need your OTP or PIN.",
])
def test_a_negated_ask_still_clears_the_secret(text) -> None:
    assert bounds.check(b("identity"), text, language="en").ok, text
