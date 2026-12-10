"""RR-142: the last-week reminder does not say the No Claim Bonus "is kept" to an owner who has none.

The owner is Ananya's shape: a 20% bonus on record, but a claim in the policy year, so the bonus is
already lost. PRD 4.3 step 3 adds "one fact: what a lapse means"; for her that fact is about cover.
"""

from __future__ import annotations

import json

import pytest

from app.channel import whatsapp_cloud as wc
from app.channel.templates import render
from app.engine import reminders

STEP = {"step": 3, "template": "renewal_last_week"}
LAPSE_FACT = "After the end date the car is not insured."


def _ananya(make_renewal, **policy):
    return make_renewal(policy={"ncb_percent": 20, "claims_in_term": 1, **policy})


def _reminder_text(renewal):
    row = dict(renewal)
    name, params = reminders._template_for(row, STEP)
    assert name == "renewal_last_week"
    return name, params, render(name, row, days_left=7, **params)


def test_an_owner_with_a_claim_in_the_policy_year_is_not_told_the_bonus_is_kept(make_renewal):
    _name, _params, message = _reminder_text(_ananya(make_renewal))
    assert "No Claim Bonus is kept" not in message.text
    assert "No Claim Bonus" not in message.text


def test_the_owner_with_no_bonus_left_gets_a_lapse_fact_that_is_true_for_her(make_renewal):
    _name, _params, message = _reminder_text(_ananya(make_renewal))
    assert LAPSE_FACT in message.text


def test_the_owner_with_no_bonus_left_goes_out_as_the_no_ncb_cloud_template(make_renewal):
    _name, _params, message = _reminder_text(_ananya(make_renewal))
    spec, values = wc.match_template(message)
    assert spec.name == "renewal_last_week_no_ncb"
    assert spec.fill(values) == message.text
    assert LAPSE_FACT in spec.body and "No Claim Bonus" not in spec.body


def test_an_owner_with_a_bonus_to_keep_still_hears_about_it(make_renewal):
    renewal = make_renewal(policy={"ncb_percent": 20, "claims_in_term": 0})
    _name, _params, message = _reminder_text(renewal)
    assert "No Claim Bonus" in message.text
    assert LAPSE_FACT not in message.text


@pytest.mark.parametrize("lang", ["hi", "mr"])
def test_the_translated_reminder_does_not_say_the_bonus_is_kept_either(make_renewal, lang):
    renewal = make_renewal(language=lang, policy={"ncb_percent": 20, "claims_in_term": 1})
    _name, _params, message = _reminder_text(renewal)
    assert "No Claim Bonus" not in message.text
    assert "बीमित" in message.text or "विमा" in message.text   # the translated lapse fact is present


def test_the_seeded_ananya_renewal_gets_the_lapse_fact_and_no_bonus_sentence(make_renewal):
    """Built from the seeded feed record itself (20% on record, one claim in the policy year)."""
    from pathlib import Path

    feed = json.loads((Path(reminders.__file__).resolve().parents[1] / "data" / "v2_renewals_due.json").read_text())
    record = next(i for i in feed["items"] if i["customer"]["full_name"] == "Ananya Deshpande")
    assert record["policy"]["ncb_percent"] == 20 and record["policy"]["claims_in_term"] == 1
    _name, _params, message = _reminder_text(make_renewal(record=record))
    assert "No Claim Bonus" not in message.text
    assert LAPSE_FACT in message.text


@pytest.mark.parametrize("claims", [0, 1])
def test_an_owner_with_no_bonus_on_record_gets_the_lapse_fact(make_renewal, claims):
    _name, _params, message = _reminder_text(make_renewal(policy={"ncb_percent": 0, "claims_in_term": claims}))
    assert "No Claim Bonus" not in message.text and LAPSE_FACT in message.text


def test_the_followup_reminder_makes_no_bonus_claim_for_this_owner(make_renewal):
    renewal = dict(_ananya(make_renewal))
    name, params = reminders._template_for(renewal, {"step": 2, "template": "renewal_followup"})
    assert name == "renewal_followup"
    assert "No Claim Bonus" not in render(name, renewal, days_left=15, **params).text
