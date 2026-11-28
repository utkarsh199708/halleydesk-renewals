"""RR-12 [T-27]: the fixes for a Tata-group demo, behind RENEWALS_TATA_FIT (off by default).

With the flag off every card is exactly what it was. With it on:

1. the prices card has four sections (what you pay, what is covered, what is not, how it compares), keeps the
   option list under it, and carries a hook for each insurer's Customer Information Sheet (a placeholder link);
2. claims-paid and garage figures without a source label are not shown, and price factors are never shown unless
   the panel names a source for them;
3. an own-damage-only card opens with a line that says so and gives the end date of the third-party cover;
4. the handoff message ends with one fixed line: call our 1600 number (a placeholder number).
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from app.ai import kb
from app.channel import templates
from app.channel.limits import validate
from app.engine import cards
from app.models import OutboundMessage
from app.quotes import catalog, compare, store

FLAG = "RENEWALS_TATA_FIT"
SECTIONS = ("What you pay", "What is covered", "What is not covered", "How it compares")
NEW_PHRASES = (*SECTIONS, "1600", "Customer Information Sheet", "Own damage only", "third-party cover")
FORBIDDEN_WORDING = ("best", "recommended", "top pick", "should buy", "guaranteed", "last chance", "hurry", "only today")


def tata():
    from app.engine import cards_tata

    return cards_tata


def text_of(messages: list[OutboundMessage] | OutboundMessage) -> str:
    if isinstance(messages, OutboundMessage):
        return messages.text
    return "\n".join(message.text for message in messages)


def priced(conn, renewal: dict) -> tuple[Any, list[Any]]:
    quote_set = store.current_quote_set(conn, renewal["id"])
    code = json.loads(renewal["record"])["policy"]["insurer_code"]
    return quote_set, compare.shortlist(quote_set, code)


def every_card(conn, renewal: dict, lang: str = "en") -> list[OutboundMessage]:
    """The price-related cards and the handoff messages of one renewal."""
    quote_set, shown = priced(conn, renewal)
    named = compare.shortlist(quote_set, json.loads(renewal["record"])["policy"]["insurer_code"], also="TATA_AIG")
    built: list[Any] = [
        cards.prices_card(renewal, quote_set, shown, lang),
        cards.prices_card(renewal, quote_set, named, lang, also="TATA_AIG", optional_rows=cards.OPTIONAL_ROW_IDS, note="A note."),
        cards.all_insurers_card(renewal, quote_set, lang),
        cards.comparison_card(renewal, quote_set, named, lang, optional_rows=cards.OPTIONAL_ROW_IDS),
        cards.handoff_message(renewal, lang),
        cards.handoff_message(renewal, lang, pay_link_paused=True),
        cards.lapsed_handoff(renewal, lang),
    ]
    flat: list[OutboundMessage] = []
    for item in built:
        flat += item if isinstance(item, list) else [item]
    return flat


@pytest.fixture
def renewals(make_renewal) -> list[dict]:
    return [
        make_renewal(),
        make_renewal(policy={"claims_in_term": 1, "ncb_percent": 20, "last_claim_month": "2026-03"}),
        make_renewal(
            vehicle={"model": "Defender", "variant": "110 X-Dynamic HSE", "fuel": "Diesel", "cubic_capacity": 2997,
                     "ex_showroom_price": 13500000, "registration_number": "MH01ZZ0001"},
            policy={"idv": 11000000},
        ),
        make_renewal(dealer={"workshop_cashless_insurers": None}, policy={"addons": [], "ncb_percent": 50}),
        make_renewal(policy={"cover_type": "own_damage"}, vehicle={"registration_date": "2025-12-12"}),
        make_renewal(policy={"cover_type": "third_party", "addons": []}),
    ]


# ------------------------------------------------------------------------------------------------------------ the flag


def test_the_flag_is_off_unless_it_is_switched_on(monkeypatch) -> None:
    assert tata().enabled() is False
    for value in ("1", "true", "yes", "on", "TRUE", " on "):
        monkeypatch.setenv(FLAG, value)
        assert tata().enabled() is True, value
    for value in ("0", "false", "no", "off", "", "maybe"):
        monkeypatch.setenv(FLAG, value)
        assert tata().enabled() is False, value


def test_with_the_flag_off_every_card_is_as_before(conn, renewals, monkeypatch) -> None:
    for lang in ("en", "hinglish"):
        for renewal in renewals:
            unset = [message.model_dump(mode="json") for message in every_card(conn, renewal, lang)]
            monkeypatch.setenv(FLAG, "off")
            off = [message.model_dump(mode="json") for message in every_card(conn, renewal, lang)]
            monkeypatch.delenv(FLAG)
            assert off == unset
            text = "\n".join(message["text"] for message in unset)
            for phrase in NEW_PHRASES:
                assert phrase not in text, phrase


def test_with_the_flag_off_the_sample_figures_and_the_handoff_wording_stay(conn, make_renewal) -> None:
    renewal = make_renewal()
    quote_set, _ = priced(conn, renewal)
    shown = compare.shortlist(quote_set, "HDFC_ERGO", also="TATA_AIG")
    text = text_of(cards.comparison_card(renewal, quote_set, shown))
    assert "claims paid 91.8%" in text
    assert "(Demo: claims-paid and garage numbers are sample figures, not published data." in text
    assert cards.handoff_message(renewal).text == (
        "I've asked a member of the Demo Motors Insurance Broking team to help. They work 9:30 am to 6:30 pm, "
        "Monday to Saturday, and will message or call you on this number. I'll stay quiet until they hand back."
    )


# ---------------------------------------------------------------------------------------- 1. the four-section price card


def test_the_price_card_has_the_four_sections_in_order(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    quote_set, shown = priced(conn, renewal)
    monkeypatch.setenv(FLAG, "on")
    built = cards.prices_card(renewal, quote_set, shown)
    text = text_of(built)
    lines = text.splitlines()
    positions = [lines.index(heading) for heading in SECTIONS]
    assert positions == sorted(positions)
    assert text.startswith("Here is what I have on record: Tata Nexon XZ+, petrol, 2022, DL3CAB1234.")
    for message in built:
        validate(message)
        assert message.category == "session"
    assert built[-1].kind == "list" and all(message.kind == "text" for message in built[:-1])


def test_what_you_pay_holds_the_same_prices_bonus_and_hold_as_today(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    quote_set, shown = priced(conn, renewal)
    standard = text_of(cards.prices_card(renewal, quote_set, shown))
    rows = [line for line in standard.splitlines() if re.match(r"^\d+\. ", line)]
    assert len(rows) == 4
    monkeypatch.setenv(FLAG, "on")
    text = text_of(cards.prices_card(renewal, quote_set, shown))
    pay = text.split("What you pay", 1)[1].split("What is covered", 1)[0]
    for row in rows:
        assert row in pay
    assert "Same cover as today, insured value ₹7,50,000, one year from 26 Dec 2026:" in pay
    assert "Prices include GST and are held until 10:00 am on 2 Dec 2026." in pay
    assert "your No Claim Bonus goes up from 25% to 35%" in pay


def test_what_is_covered_and_what_is_not_follow_the_cover_and_the_add_ons(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    renewal = make_renewal()
    quote_set, shown = priced(conn, renewal)
    text = text_of(cards.prices_card(renewal, quote_set, shown))
    covered = text.split("What is covered", 1)[1].split("What is not covered", 1)[0]
    not_covered = text.split("What is not covered", 1)[1].split("How it compares", 1)[0]
    assert "Damage to your car" in covered and "third party" in covered
    assert "zero depreciation" in covered and "roadside assistance" in covered
    assert "Insured value: ₹7,50,000" in covered
    assert "wear and tear" in not_covered
    assert "Without zero depreciation" not in not_covered  # it is in this cover
    assert "Without engine protect" in not_covered and "Without consumables cover" in not_covered
    assert "The insurer's policy wording decides what is covered; this is a short summary." in not_covered

    bare = make_renewal(policy={"addons": []})
    quote_set, shown = priced(conn, bare)
    not_covered = text_of(cards.prices_card(bare, quote_set, shown)).split("What is not covered", 1)[1]
    assert "Without zero depreciation, depreciation on replaced parts is taken off a claim." in not_covered

    liability = make_renewal(policy={"cover_type": "third_party", "addons": []})
    quote_set, shown = priced(conn, liability)
    text = text_of(cards.prices_card(liability, quote_set, shown))
    covered = text.split("What is covered", 1)[1].split("What is not covered", 1)[0]
    not_covered = text.split("What is not covered", 1)[1].split("How it compares", 1)[0]
    assert "legal liability" in covered and "Insured value" not in covered
    assert "Damage to your own car" in not_covered and "Without zero depreciation" not in not_covered


def test_how_it_compares_states_the_rule_the_cis_hook_and_the_labels(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    quote_set, shown = priced(conn, renewal)
    monkeypatch.setenv(FLAG, "on")
    text = text_of(cards.prices_card(renewal, quote_set, shown))
    section = text.split("How it compares", 1)[1]
    assert "I am showing 4 of 10 insurers by a fixed rule: your current insurer, then the three lowest premiums." in section
    assert tata().CIS_PLACEHOLDER_URL in section and "placeholder" in section
    assert "Customer Information Sheet (CIS)" in section
    assert section.rstrip().endswith("This is information to help you choose, not advice. (Demo: sample prices.)")


def test_the_cis_hook_gives_a_placeholder_until_an_insurer_link_is_loaded(conn, make_renewal, monkeypatch) -> None:
    module = tata()
    assert module.cis_link("HDFC_ERGO") == module.CIS_PLACEHOLDER_URL
    assert module.CIS_PLACEHOLDER_URL.startswith("https://example.com/")
    monkeypatch.setitem(module.CIS_LINKS, "HDFC_ERGO", "https://example.com/cis/hdfc-ergo-sample")
    assert module.cis_link("HDFC_ERGO") == "https://example.com/cis/hdfc-ergo-sample"
    renewal = make_renewal()
    quote_set, shown = priced(conn, renewal)
    monkeypatch.setenv(FLAG, "on")
    text = text_of(cards.prices_card(renewal, quote_set, shown))
    assert "HDFC ERGO: https://example.com/cis/hdfc-ergo-sample" in text
    assert f"SBI General: {module.CIS_PLACEHOLDER_URL} (placeholder link)" in text


def test_the_option_list_under_the_card_is_unchanged(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    quote_set, shown = priced(conn, renewal)
    before = cards.prices_card(renewal, quote_set, shown, optional_rows=cards.OPTIONAL_ROW_IDS)[-1]
    monkeypatch.setenv(FLAG, "on")
    after = cards.prices_card(renewal, quote_set, shown, optional_rows=cards.OPTIONAL_ROW_IDS)[-1]
    assert after.rows == before.rows and after.list_button == before.list_button == "Choose or compare"


def test_a_named_insurer_a_note_and_unanswered_insurers_still_show(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    renewal = make_renewal()
    quote_set, _ = priced(conn, renewal)
    named = compare.shortlist(quote_set, "HDFC_ERGO", also="TATA_AIG")
    text = text_of(cards.prices_card(renewal, quote_set, named, also="TATA_AIG", note="A note."))
    assert "A note." in text.split("What is covered", 1)[0]
    assert "and Tata AIG because you named it." in text

    luxury = make_renewal(vehicle={"ex_showroom_price": 13500000, "cubic_capacity": 2997}, policy={"idv": 11000000})
    quote_set, shown = priced(conn, luxury)
    text = text_of(cards.prices_card(luxury, quote_set, shown))
    assert "8 of 10 insurers returned a price." in text.split("What is covered", 1)[0]


def test_every_flag_on_card_passes_the_channel_limits(conn, renewals, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    for lang in ("en", "hinglish"):
        for renewal in renewals:
            for message in every_card(conn, renewal, lang):
                validate(message)
                assert message.text.strip()


def test_the_message_with_the_option_list_carries_a_price(conn, renewals, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    for renewal in renewals:
        quote_set, shown = priced(conn, renewal)
        last = cards.prices_card(renewal, quote_set, shown)[-1]
        assert last.kind == "list" and "₹" in last.text
    rohan = renewals[0]
    quote_set, shown = priced(conn, rohan)
    section = text_of(cards.prices_card(rohan, quote_set, shown)).split("How it compares", 1)[1]
    assert re.search(r"In plain words: SBI General costs ₹[\d,]+ less than HDFC ERGO, your current insurer\.", section)

    lowest = make_renewal(policy={"insurer_code": "SBI_GENERAL"})
    quote_set, shown = priced(conn, lowest)
    section = text_of(cards.prices_card(lowest, quote_set, shown)).split("How it compares", 1)[1]
    assert re.search(r"In plain words: SBI General, your current insurer, has the lowest premium of these 4: ₹[\d,]+\.", section)


def test_a_section_is_never_split_across_two_messages(conn, renewals, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    for renewal in renewals:
        quote_set, shown = priced(conn, renewal)
        built = cards.prices_card(renewal, quote_set, shown, also="TATA_AIG", note="A note.")
        assert 2 <= len(built) <= 3
        for message in built:
            lines = message.text.splitlines()
            assert lines[-1] not in SECTIONS
            assert lines[0] in SECTIONS or message is built[0]


def test_the_engine_sends_the_four_section_card_for_a_tap(conn, make_renewal, monkeypatch) -> None:
    import asyncio

    from app.engine.conversation import handle_inbound
    from app.engine.reminders import send_reminder
    from app.models import InboundMessage

    monkeypatch.setenv(FLAG, "on")
    renewal = make_renewal()
    send_reminder(renewal["id"], "operator")
    sent = asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="button", id="see_options", text="View policy details")))
    text = "\n".join(message["body"]["text"] for message in sent)
    for heading in SECTIONS:
        assert heading in text.splitlines()
    assert sent[-1]["kind"] == "list"


# ------------------------------------------------------------------------------- 2. sample figures and price factors hidden


def test_the_comparison_hides_figures_that_have_no_source(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    quote_set, _ = priced(conn, renewal)
    shown = compare.shortlist(quote_set, "HDFC_ERGO", also="TATA_AIG")
    monkeypatch.setenv(FLAG, "on")
    text = text_of(cards.comparison_card(renewal, quote_set, shown))
    assert "91.8" not in text and "claims paid" not in text and "garages" not in text
    assert "sample figure" not in text and '"Claims paid"' not in text
    assert "cashless at your dealer's workshop: yes" in text and "In plain words:" in text
    assert "(Demo: workshop tie-ups are sample data from the dealer record.)" in text


def test_a_sourced_figure_is_still_shown_with_its_source(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    quote_set, _ = priced(conn, renewal)
    for quote in quote_set.quotes:
        if quote.insurer_code == "HDFC_ERGO":
            quote.claims_paid.label = "Source: published annual report (sample), 2025"
    shown = compare.shortlist(quote_set, "HDFC_ERGO", also="TATA_AIG")
    monkeypatch.setenv(FLAG, "on")
    text = text_of(cards.comparison_card(renewal, quote_set, shown))
    assert "claims paid 99.5% (Source: published annual report (sample), 2025)" in text
    assert "91.8" not in text and "sample figure" not in text and "garages" not in text
    assert '"Claims paid" is the share of claims an insurer settled in a year.' in text

    section = text_of(cards.prices_card(renewal, quote_set, shown, also="TATA_AIG")).split("How it compares", 1)[1]
    assert "HDFC ERGO 99.5% (Source: published annual report (sample), 2025)" in section
    assert "91.8" not in section


def test_the_price_card_never_prints_a_sample_figure_or_a_price_factor(conn, renewals, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    factors = {f"{row['price_factor']:g}" for row in catalog.insurers()} - {"1"}
    for renewal in renewals:
        quote_set, shown = priced(conn, renewal)
        text = text_of(cards.prices_card(renewal, quote_set, shown))
        assert "claims paid" not in text.lower().replace("claims paid, where", "")
        assert "sample figure" not in text and "price factor" not in text.lower()
        for factor in factors:
            assert not re.search(rf"(?<![\d,.]){re.escape(factor)}(?![\d,])", text), factor


def test_a_price_factor_line_needs_a_source_for_every_insurer_shown(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    quote_set, shown = priced(conn, renewal)
    monkeypatch.setenv(FLAG, "on")
    real = catalog.insurer

    def sourced(code: str) -> dict | None:
        row = real(code)
        if row is not None:
            row["price_factor_source"] = "insurer rate filing (sample)"
        return row

    monkeypatch.setattr(catalog, "insurer", sourced)
    text = text_of(cards.prices_card(renewal, quote_set, shown))
    assert "Each insurer sets its own rate for the same cover (Source: insurer rate filing (sample))." in text

    def one_missing(code: str) -> dict | None:
        row = sourced(code)
        if row is not None and code == "SBI_GENERAL":
            row.pop("price_factor_source")
        return row

    monkeypatch.setattr(catalog, "insurer", one_missing)
    assert "sets its own rate" not in text_of(cards.prices_card(renewal, quote_set, shown))


def test_the_panel_file_marks_its_figures_and_factors_as_sample() -> None:
    about = json.loads(catalog.PANEL_FILE.read_text(encoding="utf-8"))["_about"]
    assert "price_factor is a SAMPLE factor" in about
    assert "price_factor_source" in about and "RENEWALS_TATA_FIT" in about


def test_the_claims_paid_note_says_unsourced_figures_are_samples() -> None:
    note = kb.load_note("claims_paid_share")
    assert "Figures without a source are samples." in note["en"]
    assert "sample" in note["hinglish"]


# --------------------------------------------------------------------------------------------- 3. the own-damage hero line


def test_an_own_damage_card_opens_with_the_third_party_end_date(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    renewal = make_renewal(policy={"cover_type": "own_damage"}, vehicle={"registration_date": "2025-12-12"})
    quote_set, shown = priced(conn, renewal)
    text = text_of(cards.prices_card(renewal, quote_set, shown))
    first = text.splitlines()[0]
    assert first == (
        "Own damage only: these prices cover damage to your own car. Your third-party cover is a separate policy "
        "that runs until 11 Dec 2028 (worked out from the registration date: a new car carries three years of "
        "third-party cover). It is not part of these prices."
    )
    covered = text.split("What is covered", 1)[1].split("What is not covered", 1)[0]
    assert "separate third-party policy" in covered


def test_the_third_party_date_on_the_record_wins(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    renewal = make_renewal(policy={"cover_type": "own_damage", "tp_expiry_date": "2027-06-30"})
    quote_set, shown = priced(conn, renewal)
    first = text_of(cards.prices_card(renewal, quote_set, shown)).splitlines()[0]
    assert "runs until 30 Jun 2027. It is not part of these prices." in first
    assert "worked out" not in first


def test_an_unknown_or_past_third_party_date_is_not_guessed(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    # Registered in Jan 2023: three years of third-party cover ended in Jan 2026, before today.
    renewal = make_renewal(policy={"cover_type": "own_damage"})
    quote_set, shown = priced(conn, renewal)
    first = text_of(cards.prices_card(renewal, quote_set, shown)).splitlines()[0]
    assert first == (
        "Own damage only: these prices cover damage to your own car. Third-party cover is a separate policy, "
        "and I do not have its end date on record; please check it. It is not part of these prices."
    )


def test_a_past_third_party_date_on_the_record_says_it_ended(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    renewal = make_renewal(policy={"cover_type": "own_damage", "tp_expiry_date": "2026-10-31"})
    quote_set, shown = priced(conn, renewal)
    first = text_of(cards.prices_card(renewal, quote_set, shown)).splitlines()[0]
    assert "Your separate third-party policy ended on 31 Oct 2026; third-party cover is required by law to drive." in first


def test_other_covers_have_no_own_damage_line(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    for policy in ({}, {"cover_type": "third_party", "addons": []}):
        renewal = make_renewal(policy=policy)
        quote_set, shown = priced(conn, renewal)
        assert "Own damage only" not in text_of(cards.prices_card(renewal, quote_set, shown))


# --------------------------------------------------------------------------------------------- 4. the 1600-number handoff


def test_the_call_line_is_one_fixed_line_with_a_placeholder_number() -> None:
    line = templates.HANDOFF_CALL_LINE
    assert "call our 1600 number" in line and "1600-000-0000" in line and "placeholder" in line
    assert "\n" not in line


def test_with_the_flag_on_every_handoff_ends_with_the_call_line(make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    monkeypatch.setenv(FLAG, "on")
    line = templates.HANDOFF_CALL_LINE
    for message in (
        cards.handoff_message(renewal),
        cards.handoff_message(renewal, pay_link_paused=True),
        cards.lapsed_handoff(renewal),
        cards.handoff_message(renewal, "hinglish"),
    ):
        assert message.text.endswith(f" {line}") and message.text.count("1600") == 2
        validate(message)
    paused = cards.handoff_message(renewal, pay_link_paused=True).text
    assert paused.index("nothing can be charged on it.") < paused.index(line)


# ------------------------------------------------------------------------------------------ the new lines, for compliance


def test_the_new_owner_lines_carry_no_sales_wording() -> None:
    lines = [*tata().STRINGS.values(), templates.HANDOFF_CALL_LINE]
    assert len(lines) >= 20
    for line in lines:
        lowered = f" {re.sub(r'[^a-z0-9 ]+', ' ', line.lower())} "
        for word in FORBIDDEN_WORDING:
            assert f" {word} " not in lowered, (word, line)
