"""RR-68: a named qualified person (POSP or BQP) on every renewed policy.

The person comes from the v2.0 data for the renewal, is printed on the policy document and is
written back in the RenewedPolicy. With no named person the policy is not issued: the engine
brings in a person instead (fail closed, nobody is made up).
"""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app import audit, clock, db
from app.models import (
    QUALIFIED_ROLES,
    PremiumBreakdown,
    Quote,
    RenewalDue,
    ResponsiblePerson,
    make_quote_id,
)
from app.payments import get_provider
from app.payments.service import apply_event, create_payment
from app.policy.issue import PolicyRefused, issue_policy
from app.policy.pdf import build_policy_pdf
from app.policy.posp import MAX_NAME, MAX_PERSON_ID, clean_person, posp_line, resolve_person
from app.v2 import get_adapter
from app.v2.builders import build_renewed_policy
from app.v2.importer import import_due
from app.v2.mock import QUALIFIED_PERSONS

ROOT = Path(__file__).resolve().parent.parent
SYNTHETIC_ID = re.compile(r"^(POSP|BQP)-DEMO-\d{4}$")
ROHAN_PERSON = {"person_id": "POSP-DEMO-0001", "name": "Priya Sample (sample POSP)", "role": "POSP"}
UNKNOWN_DEALER = {"dealer_code": "DLR-999", "dealer_name": "Demo Unlisted Motors (sample dealer)"}


def _hygiene():
    """The stand-alone hygiene helpers (tests/test_hygiene.py), loaded by path and not edited."""
    spec = importlib.util.spec_from_file_location("rr68_hygiene", ROOT / "tests" / "test_hygiene.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def make_payment(conn: Any, renewal: dict[str, Any]) -> dict[str, Any]:
    quote = Quote(
        quote_id="q-0-X", insurer_code="SBI_GENERAL", insurer_name="SBI General", cover_type="comprehensive", idv=750000,
        addons=["zero_dep"], ncb_percent=35,
        premium=PremiumBreakdown(own_damage=14000, ncb_discount=4900, addons=2500, third_party=2094, gst=2516, total=14210),
    )
    cursor = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal["id"], clock.iso(clock.now() + timedelta(days=7)), clock.iso()),
    )
    quote.quote_id = make_quote_id(int(cursor.lastrowid), "SBI_GENERAL")
    conn.execute("UPDATE quote_sets SET quotes = ? WHERE id = ?", (json.dumps([quote.model_dump(mode="json")]), cursor.lastrowid))
    return create_payment(conn, renewal["id"], quote, clock.now() + timedelta(days=7))


def settle(conn: Any, payment: dict[str, Any]) -> None:
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    assert apply_event(conn, provider.verify_callback(headers, raw))["outcome"] == "applied"


def paid_renewal(conn: Any, make_renewal: Any, **overrides: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    renewal = make_renewal(state="paid", **overrides)
    payment = make_payment(conn, renewal)
    settle(conn, payment)
    return renewal, payment


# ------------------------------------------------------------------ IN: the v2.0 data names the person


def test_every_renewal_from_the_feed_names_a_synthetic_qualified_person():
    items = get_adapter().fetch_renewals_due(clock.today() - timedelta(days=400), clock.today() + timedelta(days=400))["items"]
    assert len(items) == 60
    for item in items:
        person = item.qualified_person
        assert person is not None, item.renewal_id
        assert SYNTHETIC_ID.match(person.person_id), person.person_id
        assert person.role in ("POSP", "BQP")
        assert person.name.endswith(f"(sample {person.role})")
        assert person.person_id.startswith(person.role + "-")
    assert {i.dealer.dealer_code for i in items} <= set(QUALIFIED_PERSONS)


def test_the_import_keeps_the_person_on_the_record(conn):
    assert import_due(conn) == 60
    rohan = conn.execute("SELECT record FROM renewals WHERE owner_name = 'Rohan Mehta'").fetchone()
    record = db.from_json(rohan["record"])
    assert record["qualified_person"] == ROHAN_PERSON
    assert RenewalDue.model_validate(record).qualified_person.person_id == "POSP-DEMO-0001"


def test_the_people_and_the_feed_pass_the_hygiene_checks():
    hygiene = _hygiene()
    people = json.dumps(QUALIFIED_PERSONS, indent=1)
    assert hygiene.token_hits(people, hygiene.banned_digests()) == []
    assert hygiene.text_marker_problems(people) == []
    assert hygiene.synthetic_problems(QUALIFIED_PERSONS, hygiene.panel_codes()) == []
    # The file itself keeps the exact PRD 7.1 shape that the hygiene test pins.
    codes = hygiene.panel_codes()
    assert [p for item in hygiene.feed()["items"] for p in hygiene.feed_item_problems(item, codes)] == []
    names = {person["name"].split(" (")[0].lower() for person in QUALIFIED_PERSONS.values()}
    owners = {item["customer"]["full_name"].lower() for item in hygiene.feed()["items"]}
    assert not names & owners  # a qualified person is never one of the owners


def test_a_person_on_the_record_wins_over_the_dealer_list(renewal_record):
    own = {"person_id": "BQP-DEMO-0099", "name": "Tara Placeholder (sample BQP)", "role": "BQP"}
    record = renewal_record(qualified_person=own)
    assert resolve_person(record) == own
    assert resolve_person(renewal_record()) == ROHAN_PERSON  # no block: the v2.0 dealer list (DLR-014)


@pytest.mark.parametrize(
    "block",
    [{}, {"person_id": "", "name": "Priya Sample (sample POSP)", "role": "POSP"},
     {"person_id": "POSP-DEMO-0001", "name": "   ", "role": "POSP"},
     {"person_id": "POSP-DEMO-0001", "name": "Priya Sample (sample POSP)", "role": "agent"}],
)
def test_a_blank_or_partial_person_is_no_person(renewal_record, block):
    record = renewal_record(qualified_person=block, dealer=UNKNOWN_DEALER)
    RenewalDue.model_validate(record)  # a gap in the person never stops the import
    assert resolve_person(record) is None


@pytest.mark.parametrize("field", ["person_id", "name"])
@pytest.mark.parametrize("value", [True, {"a": 1}, ["x"]], ids=["bool", "mapping", "list"])
def test_a_non_string_id_or_name_is_never_coerced(renewal_record, field, value):
    # A non-string id/name is refused, not str()-coerced into the text "True", "{'a': 1}" or "['x']".
    block = {"person_id": "POSP-DEMO-0099", "name": "Tara Placeholder (sample POSP)", "role": "POSP"}
    block[field] = value
    assert clean_person(block) is None
    assert resolve_person(renewal_record(qualified_person=block, dealer=UNKNOWN_DEALER)) is None


def test_a_person_id_or_name_over_the_length_cap_is_no_person(renewal_record):
    block = {"person_id": "POSP-DEMO-0099", "name": "Tara Placeholder (sample POSP)", "role": "POSP"}
    over_id = dict(block, person_id="P" * (MAX_PERSON_ID + 1))
    over_name = dict(block, name="N" * (MAX_NAME + 1))
    assert clean_person(over_id) is None and clean_person(over_name) is None
    assert resolve_person(renewal_record(qualified_person=over_id, dealer=UNKNOWN_DEALER)) is None
    assert resolve_person(renewal_record(qualified_person=over_name, dealer=UNKNOWN_DEALER)) is None
    # Exactly at the cap is still accepted, and a 1 MB id is refused without being printed or written back.
    assert clean_person(dict(block, person_id="P" * MAX_PERSON_ID))["person_id"] == "P" * MAX_PERSON_ID
    assert clean_person(dict(block, name="N" * MAX_NAME))["name"] == "N" * MAX_NAME
    assert clean_person(dict(block, person_id="P" * (1024 * 1024))) is None


def test_responsible_person_role_reuses_the_qualified_roles():
    for role in QUALIFIED_ROLES:
        person = ResponsiblePerson(person_id="POSP-DEMO-0001", name="Priya Sample (sample POSP)", role=role)
        assert person.role == role
    with pytest.raises(ValidationError):
        ResponsiblePerson(person_id="POSP-DEMO-0001", name="Priya Sample (sample POSP)", role="agent")


PARTIAL_BLOCKS = [
    {"person_id": "POSP-DEMO-0099", "name": "", "role": "POSP"},
    {"person_id": "POSP-DEMO-0099", "name": "   ", "role": "POSP"},
    {"person_id": "", "name": "Tara Placeholder (sample POSP)", "role": "POSP"},
    {"person_id": "POSP-DEMO-0099", "name": "Tara Placeholder (sample POSP)", "role": "agent"},
    {"person_id": "POSP-DEMO-0099", "name": "Tara Placeholder (sample POSP)"},
    {"person_id": "POSP-DEMO-0099"},
    {"role": "POSP"},
]


@pytest.mark.parametrize("block", PARTIAL_BLOCKS)
def test_a_partial_block_at_a_listed_dealer_is_refused_not_replaced(conn, make_renewal, renewal_record, block):
    # DLR-014 has a listed person; a block v2.0 sent for this sale must never be swapped for them.
    assert resolve_person(renewal_record(qualified_person=block)) is None
    _, payment = paid_renewal(conn, make_renewal, record={"qualified_person": block})
    with pytest.raises(PolicyRefused):
        issue_policy(conn, payment["id"])
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0


@pytest.mark.parametrize("block", [None, {}, {"person_id": None, "name": None, "role": None},
                                   {"person_id": "", "name": " ", "role": ""}])
def test_an_absent_or_empty_block_asks_the_dealer_list(renewal_record, block):
    record = renewal_record()
    record["qualified_person"] = block
    assert resolve_person(record) == ROHAN_PERSON


INVISIBLE = {
    "zero width space": "​",
    "word joiner": "⁠",
    "byte order mark": "﻿",
    "zero width joiner": "‍",
    "soft hyphen": "­",
    "left-to-right mark": "‎",
    "control character": "\u0007",
    "hangul choseong filler": "\u115f",
    "hangul jungseong filler": "\u1160",
    "hangul filler": "\u3164",
    "halfwidth hangul filler": "\uffa0",
    "mixed": "​⁠ ﻿ ",
}


@pytest.mark.parametrize("field", ["name", "person_id"])
@pytest.mark.parametrize("label", sorted(INVISIBLE))
def test_an_invisible_name_or_id_refuses_the_issue(conn, make_renewal, renewal_record, field, label):
    block = {"person_id": "POSP-DEMO-0099", "name": "Tara Placeholder (sample POSP)", "role": "POSP"}
    block[field] = INVISIBLE[label] * 3
    assert resolve_person(renewal_record(qualified_person=block)) is None
    _, payment = paid_renewal(conn, make_renewal, record={"qualified_person": block})
    with pytest.raises(PolicyRefused):
        issue_policy(conn, payment["id"])
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0


def test_invisible_characters_inside_a_real_name_are_dropped(renewal_record):
    block = {"person_id": "POSP-​DEMO-0099﻿", "name": "Tara⁠ Placeholder (sample POSP)", "role": "POSP"}
    assert resolve_person(renewal_record(qualified_person=block)) == {
        "person_id": "POSP-DEMO-0099", "name": "Tara Placeholder (sample POSP)", "role": "POSP"}


# ------------------------------------------------------------------ fail closed


def test_issue_is_refused_when_no_person_is_named(conn, make_renewal):
    renewal, payment = paid_renewal(conn, make_renewal, dealer=UNKNOWN_DEALER)
    with pytest.raises(PolicyRefused) as refused:
        issue_policy(conn, payment["id"])
    assert "qualified person" in str(refused.value).lower()
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0
    assert audit.list(conn, renewal["id"], action="policy_issued") == []


async def test_a_paid_renewal_with_no_person_is_flagged_for_a_person(conn, make_renewal):
    from app.engine.conversation import REASON_NO_PERSON, handle_payment_event, release
    from app.policy.posp import REFUSAL as NO_PERSON

    renewal = make_renewal(state="payment_pending", dealer=UNKNOWN_DEALER)
    payment = make_payment(conn, renewal)
    conn.commit()
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    result = await handle_payment_event(provider.verify_callback(headers, raw))

    assert result["outcome"] == "needs a person"
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal["id"],)).fetchone())
    # The payment stands and the renewal stops at "paid" — never stranded at payment_pending with a
    # paid payment — with a person holding the case and the refusal surfaced to them, not just logged.
    assert row["state"] == "paid" and row["handled_by"] == "operator"
    assert conn.execute("SELECT status FROM payments WHERE id = ?", (payment["id"],)).fetchone()["status"] == "paid"
    # The reason fits the 200-character handoff cap whole (never cut mid-sentence) and says what to do;
    # the full refusal text is what the issue call raises, not what is stored as the reason.
    assert row["handoff_reason"] == REASON_NO_PERSON and len(REASON_NO_PERSON) <= 200
    assert row["handoff_reason"] in NO_PERSON or "qualified person" in row["handoff_reason"].lower()
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0
    events = [json.loads(r["payload"])["event"] for r in conn.execute(
        "SELECT payload FROM v2_outbox WHERE kind = 'status' AND renewal_id = ?", (renewal["id"],))]
    assert "needs_person" in events and "paid" in events and "issued" not in events

    # Once the v2.0 data names the person, the hand-back can issue the held policy.
    record = db.from_json(conn.execute("SELECT record FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()["record"])
    record["qualified_person"] = ROHAN_PERSON
    conn.execute("UPDATE renewals SET record = ? WHERE id = ?", (db.to_json(record), renewal["id"]))
    conn.commit()
    released = release(renewal["id"])
    assert released["policy"] == "issued" and released["handled_by"] == "assistant"
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 1
    assert dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal["id"],)).fetchone())["state"] == "issued"


# ------------------------------------------------------------------ OUT: on the policy and written back


def test_the_policy_and_its_document_name_the_person(conn, make_renewal):
    _, payment = paid_renewal(conn, make_renewal)
    policy = issue_policy(conn, payment["id"])
    assert policy["qualified_person"] == ROHAN_PERSON
    data = build_policy_pdf(policy)
    assert b"POSP-DEMO-0001" in data and b"Priya Sample (sample POSP)" in data.replace(b"\\(", b"(").replace(b"\\)", b")")
    assert b"Qualified person (POSP)" in data.replace(b"\\(", b"(").replace(b"\\)", b")")


def test_a_devangari_name_is_drawn_not_a_question_mark(conn, make_renewal):
    person = {"person_id": "POSP-DEMO-0099", "name": "अनुराग शर्मा", "role": "POSP"}
    _, payment = paid_renewal(conn, make_renewal, record={"qualified_person": person})
    policy = issue_policy(conn, payment["id"])
    data = build_policy_pdf(policy)
    # The qualified-person line is outside latin-1, so it is drawn through the embedded font as a
    # UTF-16BE hex string: the Devanagari name is present, and Mukta (which covers it) is embedded.
    value = "अनुराग शर्मा  |  ID POSP-DEMO-0099"
    assert f"<{value.encode('utf-16-be').hex().upper()}>".encode() in data
    assert b"Mukta-Regular" in data
    # The font must actually map every code point drawn: each is in /W and has a non-zero CIDToGIDMap entry.
    import re

    widths = {code for code, _width in re.findall(rb"(\d+) \[(\d+)\]", re.search(rb"/W \[(.*?)\] /CIDToGIDMap", data).group(1))}
    cid_obj = int(re.search(rb"/CIDToGIDMap (\d+) 0 R", data).group(1))
    body = data.split(f"\n{cid_obj} 0 obj\n".encode())[1].split(b"stream\n", 1)[1].split(b"\nendstream")[0]
    for char in set(value):
        code = ord(char)
        assert str(code).encode() in widths, hex(code)
        assert body[2 * code : 2 * code + 2] != b"\x00\x00", hex(code)


def test_a_latin_only_policy_does_not_embed_the_font(conn, make_renewal):
    _, payment = paid_renewal(conn, make_renewal)
    data = build_policy_pdf(issue_policy(conn, payment["id"]))
    assert b"Mukta" not in data and b"/F3" not in data
    assert len(data) < 20_000


def test_a_devanagari_policy_embeds_the_font_deflated(conn, make_renewal):
    person = {"person_id": "POSP-DEMO-0099", "name": "अनुराग शर्मा", "role": "POSP"}
    _, payment = paid_renewal(conn, make_renewal, record={"qualified_person": person})
    data = build_policy_pdf(issue_policy(conn, payment["id"]))
    assert b"Mukta-Regular" in data and len(data) < 250_000  # deflated; no subsetting library is a dependency


def test_the_person_is_captured_at_issue_and_kept(conn, make_renewal, monkeypatch):
    import app.v2.mock

    _, payment = paid_renewal(conn, make_renewal)
    first = issue_policy(conn, payment["id"])
    monkeypatch.setattr(app.v2.mock, "QUALIFIED_PERSONS", {})  # the dealer list changes later
    assert issue_policy(conn, payment["id"])["qualified_person"] == first["qualified_person"] == ROHAN_PERSON


def test_the_renewed_policy_writes_the_person_back(conn, make_renewal):
    renewal, payment = paid_renewal(conn, make_renewal)
    issue_policy(conn, payment["id"])
    payload = build_renewed_policy(conn, renewal["id"])
    assert payload.qualified_person.model_dump() == ROHAN_PERSON
    ack = get_adapter().push_renewed_policy(conn, payload)
    assert ack.accepted
    stored = json.loads(conn.execute("SELECT payload FROM v2_outbox WHERE kind = 'renewed_policy'").fetchone()["payload"])
    assert stored["qualified_person"] == ROHAN_PERSON


def test_no_write_back_without_a_person(conn, make_renewal):
    # A policy issued before the rule stores no person. The dealer (DLR-014) has a current person,
    # but "as printed on the policy" wins: nothing is invented and nothing is written back.
    renewal, payment = paid_renewal(conn, make_renewal)
    conn.execute(  # an old policy, issued before the rule, with no person anywhere
        "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at) VALUES (?, ?, ?, ?, ?)",
        (renewal["id"], payment["id"], "DEMO-SBI_GENERAL-2026-000777",
         db.to_json({"insurer_code": "SBI_GENERAL", "cover_type": "comprehensive", "start_date": "2026-12-26",
                     "end_date": "2027-12-25", "idv": 750000, "ncb_percent": 35, "addons": [],
                     "premium": {"own_damage": 1, "ncb_discount": 0, "addons": 0, "third_party": 0, "net": 1, "gst": 0,
                                 "total": 1}}),
         clock.iso()),
    )
    payload = build_renewed_policy(conn, renewal["id"])
    assert payload.qualified_person is None  # not the dealer's current person
    ack = get_adapter().push_renewed_policy(conn, payload)
    assert ack.accepted
    stored = json.loads(conn.execute("SELECT payload FROM v2_outbox WHERE kind = 'renewed_policy'").fetchone()["payload"])
    assert stored["qualified_person"] is None


# ------------------------------------------------------------------ the summary line helper


def test_posp_line_reads_a_policy_a_record_a_model_and_a_row(conn, make_renewal, renewal_record):
    expected = "Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001"
    record = renewal_record()
    assert posp_line(record) == expected
    assert posp_line(RenewalDue.model_validate(record)) == expected
    assert posp_line(make_renewal()) == expected  # a renewals row, record held as JSON
    assert posp_line({"qualified_person": ROHAN_PERSON}) == expected  # an issued policy
    assert posp_line(renewal_record(dealer=UNKNOWN_DEALER)) is None
    assert posp_line(None) is None


def test_the_summary_card_and_policy_message_name_the_person(conn, make_renewal):
    from app.channel import templates
    from app.engine import cards
    from app.quotes import compare, store

    def summary(renewal):
        quote_set = store.current_quote_set(conn, renewal["id"])
        quote = next(q for q in quote_set.quotes if q.insurer_code == "HDFC_ERGO")
        return cards.summary_card(renewal, quote, quote_set)[0].text

    assert "Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001" in summary(make_renewal())
    assert "Qualified person" not in summary(make_renewal(dealer=UNKNOWN_DEALER))

    message = templates.render(
        "policy_issued", make_renewal(),
        insurer="SBI_GENERAL", policy_number="DEMO-SBI_GENERAL-2026-000123",
        period_start="2026-12-26", period_end="2027-12-25",
        person_line="Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001",
    )
    assert "Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001" in message.text


# ------------------------------------------------------------------ placeholder text is no person (gate round 3)

PLACEHOLDERS = ["N/A", "n/a", "NA", "None", "none", "null", "NULL", "nil", "TBD", "t.b.d.", "TBA", "Unknown", "UNKNOWN",
                "not applicable", "Not-Applicable", "nobody", "0", "-", "x", "X", " n / a "]


def _person_with(field: str, value: str) -> dict[str, str]:
    block = {"person_id": "POSP-DEMO-0099", "name": "Tara Placeholder (sample POSP)", "role": "POSP"}
    block[field] = value
    return block


@pytest.mark.parametrize("field", ["name", "person_id"])
@pytest.mark.parametrize("value", PLACEHOLDERS)
def test_a_placeholder_name_or_id_refuses_the_issue(conn, make_renewal, renewal_record, field, value):
    block = _person_with(field, value)
    assert resolve_person(renewal_record(qualified_person=block)) is None
    _, payment = paid_renewal(conn, make_renewal, record={"qualified_person": block})
    with pytest.raises(PolicyRefused):
        issue_policy(conn, payment["id"])
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0


@pytest.mark.parametrize("field", ["name", "person_id"])
@pytest.mark.parametrize("value", ["N/A", "None", "null", "TBD", "Unknown", "0", "NA", "nil", "TBA", "not applicable",
                                   "nobody", "-", "x"])
async def test_a_placeholder_person_is_flagged_through_the_engine(conn, make_renewal, field, value):
    from app.engine.conversation import handle_payment_event

    renewal = make_renewal(state="payment_pending", record={"qualified_person": _person_with(field, value)})
    payment = make_payment(conn, renewal)
    conn.commit()
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    result = await handle_payment_event(provider.verify_callback(headers, raw))
    assert result["outcome"] == "needs a person"
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal["id"],)).fetchone())
    assert row["state"] != "issued" and row["handled_by"] == "operator"
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM v2_outbox WHERE kind = 'renewed_policy'").fetchone()[0] == 0


@pytest.mark.parametrize("name", ["Nadia Sample (sample POSP)", "Tba Kumar (sample POSP)", "Xavier Demo (sample BQP)",
                                  "Noneh Placeholder (sample POSP)"])
def test_a_real_name_that_starts_like_a_placeholder_is_kept(renewal_record, name):
    block = _person_with("name", name)
    assert resolve_person(renewal_record(qualified_person=block))["name"] == name


# ------------------------------------------------------------------ a loosely typed block never stops the import


@pytest.mark.parametrize(
    "block, expected",
    [({"person_id": 12345, "name": "Tara Placeholder (sample POSP)", "role": "POSP"}, "12345"),
     ("POSP-DEMO-0099", None),
     (["POSP-DEMO-0099", "Tara Placeholder (sample POSP)"], None),
     (12345, None),
     ({"person_id": ["POSP-DEMO-0099"], "name": "Tara Placeholder (sample POSP)", "role": "POSP"}, None),
     ({"person_id": "POSP-DEMO-0099", "name": {"first": "Tara"}, "role": "POSP"}, None),
     ({"person_id": True, "name": "Tara Placeholder (sample POSP)", "role": "POSP"}, None)],
)
def test_a_wrongly_typed_block_is_judged_not_fatal(monkeypatch, block, expected):
    import app.v2.mock

    real = app.v2.mock.load_feed()
    real[0]["qualified_person"] = block
    monkeypatch.setattr(app.v2.mock, "load_feed", lambda: real)
    items = get_adapter().fetch_renewals_due(clock.today() - timedelta(days=400), clock.today() + timedelta(days=400))["items"]
    assert len(items) == 60
    first = next(i for i in items if i.renewal_id == real[0]["renewal_id"])
    person = resolve_person(first.to_record())
    assert (person["person_id"] if person else None) == expected
    if expected is None:  # a block was sent but names nobody: the dealer's person is never put in its place
        assert resolve_person(first) is None


def test_the_refusal_says_how_a_person_fixes_it():
    from app.policy.posp import REFUSAL

    assert "record" in REFUSAL.lower() and "v2.0" in REFUSAL
