"""RR-124: a reminder states the policy end date once, with the days remaining.

The first reminder used to say "...ends on 28 Dec 2026, in 30 days. Your policy expires on 28 Dec 2026; cover ends
on that date." The second sentence is gone from the first reminder and from the last-week reminder, which carried
the same sentence. The simulator wording, the Cloud API templates (RR-18) and the Hindi and Marathi bodies change
together, so a reminder still goes out on the Cloud channel as its template, word for word.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from app import i18n
from app.channel import templates
from app.channel import whatsapp_cloud as wc
from app.channel.templates import format_date, render

REPEATED = ("expires on", "cover ends on that date")
CASES = [
    ("renewal_first", 30, "in 30 days"),
    ("renewal_first", 1, "ends tomorrow at midnight"),
    ("renewal_last_week", 7, "in 7 days"),
    ("renewal_last_week", 1, "ends tomorrow at midnight"),
    ("renewal_last_week", 0, "ends today at midnight"),
]


@pytest.fixture(autouse=True)
def _utility_by_default(monkeypatch):
    monkeypatch.delenv("RENEWALS_REMINDER_STYLE", raising=False)


def _row(conn, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def _end_date(renewal: dict[str, Any]) -> str:
    return format_date(templates._Facts(renewal).expiry)


@pytest.mark.parametrize("name, days_left, when", CASES)
def test_the_reminder_states_the_end_date_once_with_the_days_remaining(make_renewal, name, days_left, when) -> None:
    renewal = make_renewal()
    text = render(name, renewal, days_left=days_left).text
    assert text.count(_end_date(renewal)) == 1, text
    assert when in text
    assert not [phrase for phrase in REPEATED if phrase in text], text


def test_the_first_reminder_reads_as_four_plain_lines(make_renewal) -> None:
    renewal = make_renewal()
    assert render("renewal_first", renewal, days_left=30).text.split("\n") == [
        "Hi Rohan, this is Ria, the automated renewal assistant of Demo Motors Insurance Broking.",
        f"The insurance policy on your Tata Nexon (DL3C••1234) ends on {_end_date(renewal)}, in 30 days.",
        "You bought this policy through Demo Motors Dwarka (sample dealer).",
        "Reply STOP at any time to stop these messages.",
    ]


def test_the_last_week_reminder_keeps_the_no_claim_bonus_rule(make_renewal) -> None:
    renewal = make_renewal()
    assert render("renewal_last_week", renewal, days_left=7).text.split("\n") == [
        "Hi Rohan, this is Ria, the automated renewal assistant of Demo Motors Insurance Broking.",
        f"The insurance policy on your Tata Nexon (DL3C••1234) ends on {_end_date(renewal)}, in 7 days.",
        "No Claim Bonus is kept only if the policy is renewed within 90 days of expiry.",
        "Reply STOP at any time to stop these messages.",
    ]


# ---------------------------------------------------------------- the Cloud API templates (RR-18)


@pytest.mark.parametrize("cloud_name", ["renewal_first", "renewal_last_week"])
def test_the_cloud_template_does_not_repeat_the_end_date(cloud_name) -> None:
    spec = wc.template_spec(cloud_name)
    assert not [phrase for phrase in REPEATED if phrase in spec.body], spec.body
    assert "policy end date" not in [label for label, _example in spec.params]


@pytest.mark.parametrize("spec", wc.all_template_specs(), ids=lambda spec: spec.name)
def test_every_cloud_template_numbers_its_parameters_in_order_with_none_unused(spec) -> None:
    numbers = [int(n) for n in re.findall(r"\{\{(\d+)\}\}", spec.body)]
    assert numbers == list(range(1, len(spec.params) + 1)), spec.name


@pytest.mark.parametrize("name, days_left, when", CASES)
def test_the_reminder_still_goes_out_as_its_cloud_template_word_for_word(conn, make_renewal, name, days_left, when) -> None:
    renewal = make_renewal()
    message = render(name, _row(conn, renewal["id"]), days_left=days_left)
    spec, values = wc.match_template(message)
    assert spec.name == name and len(values) == len(spec.params)
    assert spec.fill(values) == message.text
    assert values.count(_end_date(renewal)) == 0  # the date travels inside "when the policy ends", not on its own
    assert values[3].startswith("ends ") and _end_date(renewal) in values[3]
    submitted = wc.build_template_submission(name, base_url="https://renewals.example.com")
    body = next(c for c in submitted["components"] if c["type"] == "BODY")
    assert body["text"] == spec.body and len(body["example"]["body_text"][0]) == len(spec.params)
    assert submitted["category"] == "UTILITY"


# ---------------------------------------------------------------- Hindi and Marathi


@pytest.mark.parametrize("lang", ["hi", "mr"])
@pytest.mark.parametrize("name, days_left, when", CASES)
def test_the_translated_reminder_states_the_end_date_once(make_renewal, lang, name, days_left, when) -> None:
    renewal = make_renewal(language=lang)
    english = render(name, make_renewal(), days_left=days_left).text
    text = render(name, renewal, days_left=days_left).text
    assert text.count(_end_date(renewal)) == 1, text
    assert len(text.split("\n")) == len(english.split("\n")), text


def test_no_language_keeps_the_repeated_sentence() -> None:
    assert "tpl.expires" not in i18n.template_keys("en")
    for lang in ("hi", "mr"):
        assert "tpl.expires" not in i18n.table(lang)
