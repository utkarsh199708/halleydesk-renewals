"""The assistant's tools (app/ai/tools.py): schemas, binding to one renewal, read-only behaviour (PRD 11.6, R-1, R-11, FR-17)."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from app import audit, db
from app.ai.tools import TOOL_NAMES, TOOL_SCHEMAS, ToolBox
from app.quotes import store

EXPECTED = {"get_renewal", "get_quotes", "compare_quotes", "explain_price_change", "explain_term", "get_status",
            "show_options", "request_person"}
FORBIDDEN_TOKENS = {"choose", "chosen", "select", "pick", "confirm", "pay", "payment", "issue", "opt", "optout", "unsubscribe",
                    "stop", "set", "update", "apply", "buy", "cancel", "delete", "create", "discount", "reprice"}

CALLS = [
    ("get_renewal", {}),
    ("get_quotes", {}),
    ("get_quotes", {"cover_type": "third_party"}),
    ("get_quotes", {"addons": ["roadside_assistance"]}),
    ("compare_quotes", {}),
    ("compare_quotes", {"insurers": ["SBI General", "hdfc"]}),
    ("explain_price_change", {}),
    ("explain_term", {"term": "zero dep"}),
    ("explain_term", {"term": "idv"}),
    ("get_status", {}),
    ("show_options", {}),
    ("request_person", {"reason": "owner asked"}),
]


def _snapshot(conn: Any) -> dict[str, list[dict[str, Any]]]:
    return {table: [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]
            for table in ("renewals", "payments", "policies")}


def _all_properties(schema: dict[str, Any]) -> list[str]:
    names = []
    for key, value in schema.get("properties", {}).items():
        names.append(key)
        if isinstance(value, dict):
            names += _all_properties(value)
            if isinstance(value.get("items"), dict):
                names += _all_properties(value["items"])
    return names


# ------------------------------------------------------------------------------------------------ schemas


def test_there_are_exactly_the_eight_tools_and_each_is_strict() -> None:
    assert len(TOOL_SCHEMAS) == 8
    assert set(TOOL_NAMES) == EXPECTED
    for tool in TOOL_SCHEMAS:
        assert set(tool) == {"name", "description", "input_schema", "strict"}
        assert tool["strict"] is True
        schema = tool["input_schema"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert isinstance(schema["required"], list)
        assert set(schema["required"]) <= set(schema["properties"])
        assert tool["description"].strip()


def test_no_tool_takes_a_renewal_or_any_other_id() -> None:
    for tool in TOOL_SCHEMAS:
        for name in _all_properties(tool["input_schema"]):
            lowered = name.lower()
            assert "renewal" not in lowered and "conversation" not in lowered
            assert not re.search(r"(^|_)id(s)?$", lowered), f"{tool['name']} takes {name}"
            assert "quote" not in lowered, f"{tool['name']} takes {name}"


def test_show_options_has_no_parameters_and_request_person_only_a_reason() -> None:
    schemas = {tool["name"]: tool["input_schema"] for tool in TOOL_SCHEMAS}
    assert schemas["show_options"]["properties"] == {}
    assert schemas["show_options"]["required"] == []
    assert list(schemas["request_person"]["properties"]) == ["reason"]
    assert schemas["request_person"]["required"] == ["reason"]


def test_no_tool_name_suggests_an_action() -> None:
    for name in TOOL_NAMES:
        tokens = set(name.split("_"))
        assert not tokens & FORBIDDEN_TOKENS, name
        assert name.split("_")[0] in {"get", "compare", "explain", "show", "request"}, name
    # The one name with "price" in it explains; it does not change anything.
    assert "explain_price_change" in TOOL_NAMES


# ------------------------------------------------------------------------------------------------ behaviour


def test_every_tool_returns_json_and_leaves_renewals_payments_and_policies_alone(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    quote_set = store.current_quote_set(conn, renewal["id"])
    quote = quote_set.quotes[0]
    conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, provider_ref, attempts) "
        "VALUES (?, ?, ?, ?, ?, 'pending', 'DEMO-PAY-ABC123', 1)",
        (renewal["id"], quote_set.id, quote.quote_id, quote.insurer_code, int(quote.premium.total)),
    )
    before = _snapshot(conn)

    box = ToolBox(conn, renewal["id"])
    for name, args in CALLS:
        result = box.call(name, args)
        assert "error" not in result, (name, result)
        json.dumps(result)

    assert _snapshot(conn) == before
    assert [c["name"] for c in box.calls] == [name for name, _ in CALLS]
    assert all(set(c) == {"name", "input", "result"} for c in box.calls)
    audited = audit.list(conn, renewal["id"], action="tool_called")
    assert [row["detail"]["name"] for row in audited] == [name for name, _ in CALLS]


def test_show_options_and_request_person_only_record_an_intent(conn, make_renewal) -> None:
    renewal = make_renewal(state="engaged")
    before = _snapshot(conn)
    quote_sets = conn.execute("SELECT COUNT(*) FROM quote_sets").fetchone()[0]
    box = ToolBox(conn, renewal["id"])
    assert box.intents == {"show_options": False, "request_person": None}

    assert box.call("show_options", {})["ok"] is True
    assert box.call("request_person", {"reason": "owner wants a call"})["ok"] is True

    assert box.options_requested is True
    assert box.person_reason == "owner wants a call"
    assert _snapshot(conn) == before
    assert conn.execute("SELECT COUNT(*) FROM quote_sets").fetchone()[0] == quote_sets
    other = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action != 'tool_called'").fetchone()[0]
    assert other == 0


def test_show_options_refuses_any_argument(conn, make_renewal) -> None:
    renewal = make_renewal()
    box = ToolBox(conn, renewal["id"])
    result = box.call("show_options", {"insurers": ["SBI General"]})
    assert "error" in result
    assert box.options_requested is False


def test_a_toolbox_cannot_reach_another_renewal(conn, make_renewal) -> None:
    a = make_renewal()
    b = make_renewal(
        customer={"full_name": "Ananya Deshpande", "customer_id": "V2-CUS-000002", "mobile_e164": "+910000000102",
                  "email": "ananya.deshpande@example.com"},
        vehicle={"registration_number": "MH12AB1234", "model": "Harrier"},
    )
    box = ToolBox(conn, a["id"])
    for name, args in CALLS:
        for sneaky in ({"renewal_id": b["id"]}, {"renewal": b["id"]}, {"id": b["id"]}):
            result = box.call(name, {**args, **sneaky})
            assert "error" in result, (name, sneaky)
        box.call(name, args)
    probe = box.call("compare_quotes", {"insurers": [str(b["id"]), b["v2_renewal_id"], "MH12AB1234"]})
    assert probe["options"] == [] and len(probe["unknown_insurers"]) == 3  # the input is echoed back as unknown, nothing more
    dumped = json.dumps([c["result"] for c in box.calls[:-1]])
    assert "Ananya" not in dumped and "MH12AB1234" not in dumped and "Harrier" not in dumped
    assert box.call("get_renewal")["owner_first_name"] == "Rohan"
    assert conn.execute("SELECT COUNT(*) FROM quote_sets WHERE renewal_id = ?", (b["id"],)).fetchone()[0] == 0


def test_get_renewal_has_the_facts_and_no_contact_details(conn, make_renewal) -> None:
    renewal = make_renewal()
    result = ToolBox(conn, renewal["id"]).call("get_renewal")
    assert result["owner_first_name"] == "Rohan"
    assert result["vehicle"]["model"] == "Nexon"
    assert result["current_insurer"] == {"code": "HDFC_ERGO", "name": "HDFC ERGO"}
    assert result["end_date"] == renewal["expiry_date"]
    assert result["days_left"] == 30
    assert (result["ncb_percent_now"], result["ncb_percent_at_renewal"]) == (25, 35)
    assert result["claims_in_term"] == 0
    assert result["dealer_name"] == "Demo Motors Dwarka (sample dealer)"
    dumped = json.dumps(result).lower()
    assert "910000000101" not in dumped and "example.com" not in dumped
    assert "mobile" not in dumped and "email" not in dumped and "phone" not in dumped


def test_compare_quotes_gives_the_differences_and_the_workshop_fact(conn, make_renewal) -> None:
    renewal = make_renewal()
    facts = ToolBox(conn, renewal["id"]).call("compare_quotes")
    assert len(facts["options"]) == 4
    assert facts["options"][0]["is_current_insurer"] is True
    lowest = facts["lowest_premium"]
    current = facts["options"][0]["premium"]
    for option in facts["options"]:
        assert option["difference_vs_lowest"] == option["premium"] - lowest
        assert option["difference_vs_current"] == option["premium"] - current
        assert isinstance(option["cashless_at_dealer_workshop"], bool)
    workshop = {o["insurer_code"]: o["cashless_at_dealer_workshop"] for o in facts["options"]}
    assert workshop["HDFC_ERGO"] is True and workshop["SBI_GENERAL"] is False
    assert facts["dealer_name"] == "Demo Motors Dwarka (sample dealer)"
    assert all("quote_id" not in option for option in facts["options"])


def test_compare_quotes_for_two_named_insurers_states_the_gap(conn, make_renewal) -> None:
    renewal = make_renewal()
    facts = ToolBox(conn, renewal["id"]).call("compare_quotes", {"insurers": ["sbi", "HDFC ERGO"]})
    codes = [o["insurer_code"] for o in facts["options"]]
    assert codes == ["SBI_GENERAL", "HDFC_ERGO"]
    gap = facts["difference_between_the_two"]
    assert gap["amount"] == abs(facts["options"][0]["premium"] - facts["options"][1]["premium"])
    assert facts["unknown_insurers"] == []


def test_explain_price_change_lines_add_up(conn, make_renewal) -> None:
    renewal = make_renewal(policy={"claims_in_term": 1, "ncb_percent": 20, "last_claim_month": "2026-03"})
    result = ToolBox(conn, renewal["id"]).call("explain_price_change")
    assert result["available"] is True
    assert sum(line["change"] for line in result["lines"]) == result["difference"]
    assert result["new_ncb_percent"] == 0
    assert result["last_claim_month"] == "2026-03"


def test_explain_term_uses_the_reply_language_and_adds_the_owners_figure(conn, make_renewal) -> None:
    renewal = make_renewal()
    english = ToolBox(conn, renewal["id"]).call("explain_term", {"term": "zero dep"})
    hinglish = ToolBox(conn, renewal["id"], language="hinglish").call("explain_term", {"term": "zero dep"})
    assert english["found"] and english["term"] == "zero_dep"
    assert english["text"] != hinglish["text"]
    assert english["your_figure"]["price_before_gst"] > 0
    assert ToolBox(conn, renewal["id"]).call("explain_term", {"term": "astrology"})["found"] is False


def test_get_status_reports_state_and_payment(conn, make_renewal) -> None:
    renewal = make_renewal(state="payment_pending")
    quote_set = store.current_quote_set(conn, renewal["id"])
    quote = quote_set.quotes[0]
    conn.execute("UPDATE renewals SET chosen_quote_id = ? WHERE id = ?", (quote.quote_id, renewal["id"]))
    conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, attempts) "
        "VALUES (?, ?, ?, ?, ?, 'pending', 0)",
        (renewal["id"], quote_set.id, quote.quote_id, quote.insurer_code, int(quote.premium.total)),
    )
    status = ToolBox(conn, renewal["id"]).call("get_status")
    assert status["state"] == "payment_pending"
    assert status["chosen"]["insurer_name"] == quote.insurer_name
    assert status["payment"]["status"] == "pending"
    assert status["payment"]["amount"] == int(quote.premium.total)
    assert status["policy"] is None


@pytest.mark.parametrize("name, args", [
    ("issue_policy", {}), ("choose_quote", {"quote_id": "q-1-SBI_GENERAL"}), ("", {}),
])
def test_an_unknown_tool_gives_an_error_and_is_recorded(conn, make_renewal, name, args) -> None:
    renewal = make_renewal()
    box = ToolBox(conn, renewal["id"])
    result = box.call(name, args)
    assert "error" in result
    assert box.calls[-1]["name"] == name and box.calls[-1]["result"] == result
    row = audit.list(conn, renewal["id"], action="tool_called")[-1]
    assert row["detail"]["ok"] is False


def test_bad_input_gives_an_error_not_an_exception(conn, make_renewal) -> None:
    renewal = make_renewal()
    box = ToolBox(conn, renewal["id"])
    assert "error" in box.call("get_quotes", {"cover_type": "platinum"})
    assert "error" in box.call("get_quotes", {"addons": ["free_fuel"]})
    assert "error" in box.call("explain_term", {})
    assert "error" in box.call("request_person", {"reason": 5})
    assert box.person_reason is None


def test_a_missing_renewal_gives_an_error(conn) -> None:
    box = ToolBox(conn, 999)
    assert "error" in box.call("get_renewal")
    assert db.from_json("[]") == []
