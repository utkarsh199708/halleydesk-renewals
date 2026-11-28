"""RR-71 [P-02]: the broker-owned, versioned ranking rule file (no key, no network).

The rule file is the only thing that orders insurers besides price. Only a version that compliance
approved (an approval whose digest matches the rules, by someone other than the author) is applied;
every order and shortlist logs the rule version and the reason each insurer was shown; the approval
record is readable at /api/ranking/rules behind the console's access gate.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import date, datetime, timedelta

import pytest

from app import clock
from app.quotes import compare, pricing, ranking_rules

TODAY = date(2026, 11, 25)
SHIPPED_SHORTLIST = ["HDFC_ERGO", "SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA"]


def digest(rules: dict) -> str:
    """The canonical digest the doc tells compliance to sign (written out here, not taken from the module)."""
    text = json.dumps(rules, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def shipped() -> dict:
    return json.loads(ranking_rules.RULES_FILE.read_text(encoding="utf-8"))


def version(number: int, *, approved: bool = True, effective: str = "2026-11-01T00:00:00+05:30", **rules) -> dict:
    """One version laid over the shipped v1 rules, approved by a second person unless told not to."""
    body = copy.deepcopy(shipped()["versions"][0]["rules"])
    body.update(rules)
    entry = {
        "version": number,
        "effective_from": effective,
        "change_note": f"test version {number}",
        "rules": body,
        "drafted_by": {"name": "Operations lead (sample)", "role": "Operations"},
    }
    if approved:
        entry["approval"] = {
            "approved_by": "Compliance officer (sample)",
            "role": "Principal Officer (sample)",
            "approved_at": "2026-10-30T16:00:00+05:30",
            "rules_sha256": digest(body),
        }
    return entry


@pytest.fixture
def rule_file(tmp_path, monkeypatch):
    """write(versions) puts a rule file in tmp and points RENEWALS_RANKING_RULES_FILE at it."""
    path = tmp_path / "ranking_rules.json"
    monkeypatch.setenv("RENEWALS_RANKING_RULES_FILE", str(path))

    def write(versions: list[dict], **top) -> None:
        doc = {"_about": "test rule file", "broker": "Demo Motors Insurance Broking", "versions": versions, **top}
        path.write_text(json.dumps(doc), encoding="utf-8")

    return write


@pytest.fixture
def rohan_set(renewal_record):
    quote_set = pricing.price_renewal(renewal_record(), today=TODAY)
    return quote_set.model_copy(update={"id": 41, "renewal_id": 7, "created_at": clock.now()})


def codes(quotes):
    return [quote.insurer_code for quote in quotes]


def log_lines() -> list[dict]:
    path = ranking_rules.log_path()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ---------------------------------------------------------------- the shipped file


def test_the_shipped_file_has_one_approved_version_that_keeps_todays_order():
    book = ranking_rules.load()
    active = ranking_rules.active()
    assert active.version == 1 and active.approved
    assert active.approved_by == "Compliance officer (sample)"
    assert book.versions[0].status == "approved"
    entry = shipped()["versions"][0]
    assert entry["approval"]["rules_sha256"] == digest(entry["rules"]) == ranking_rules.digest(entry["rules"])
    assert entry["rules"]["current_insurer_first"] is True and entry["rules"]["shortlist_lowest_count"] == 3


def test_the_demo_order_and_shortlist_do_not_change(rohan_set):
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == SHIPPED_SHORTLIST
    ordered = compare.order(rohan_set, "HDFC_ERGO")
    assert ordered[0].insurer_code == "HDFC_ERGO" and len(ordered) == 10
    rest = [(int(q.premium.total), q.insurer_code) for q in ordered[1:]]
    assert rest == sorted(rest)


# ---------------------------------------------------------------- the file decides


def test_an_approved_version_comes_into_force(rule_file, rohan_set):
    rule_file([version(1), version(2, group_share_cap_percent=30)])
    active = ranking_rules.active()
    assert active.version == 2 and active.rules.group_share_cap_percent == 30
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == SHIPPED_SHORTLIST
    compare.shortlist(rohan_set, "HDFC_ERGO")
    assert log_lines()[-1]["rule_version"] == 2


# The card, its Hinglish copy, the re-priced card and the assistant all state the fixed rule
# ("your current insurer, then the three lowest premiums"). Until that wording follows the file, a
# version that changes the count or the order would make the product misstate its own rule to owners.


@pytest.mark.parametrize(
    "change, rule",
    [
        ({"shortlist_lowest_count": 2}, "shortlist_lowest_count"),
        ({"shortlist_lowest_count": 4}, "shortlist_lowest_count"),
        ({"shortlist_lowest_count": 9}, "shortlist_lowest_count"),
        ({"current_insurer_first": False}, "current_insurer_first"),
    ],
)
def test_an_approved_version_the_owner_text_cannot_state_is_not_applied(rule_file, rohan_set, change, rule):
    rule_file([version(1), version(2, **change)])
    book = ranking_rules.load()
    flagged = book.versions[1]
    assert flagged.status == "not applied: the owner-facing wording states a different rule"
    assert not flagged.approved
    problem = " ".join(flagged.problems)
    assert rule in problem and "card wording" in problem
    assert "app/engine/cards.py prices.footer" in problem and "app/ai/render.py" in problem
    assert ranking_rules.active().version == 1
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == SHIPPED_SHORTLIST
    ordered = compare.order(rohan_set, "HDFC_ERGO")
    assert ordered[0].insurer_code == "HDFC_ERGO"


def test_a_lone_version_the_owner_text_cannot_state_gives_the_built_in_order(rule_file, rohan_set):
    rule_file([version(1, current_insurer_first=False, shortlist_lowest_count=2)])
    active = ranking_rules.active()
    assert active.version == 0 and "no approved version" in active.problem
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == SHIPPED_SHORTLIST


def test_the_endpoint_names_the_card_wording_for_a_flagged_version(client, rule_file):
    rule_file([version(1), version(2, shortlist_lowest_count=2)])
    body = client.get("/api/ranking/rules").json()
    second = body["versions"][1]
    assert second["status"].startswith("not applied") and second["in_force"] is False
    assert any("card wording" in problem for problem in second["problems"])
    assert body["active"]["version"] == 1


def test_a_draft_is_not_applied(rule_file, rohan_set):
    rule_file([version(1), version(2, approved=False, group_share_cap_percent=30)])
    book = ranking_rules.load()
    assert [v.status for v in book.versions] == ["approved", "draft"]
    assert ranking_rules.active().version == 1
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == SHIPPED_SHORTLIST


def test_an_edit_after_sign_off_voids_the_approval(rule_file, rohan_set):
    edited = version(2, group_share_cap_percent=30)
    edited["rules"]["group_share_cap_percent"] = 40  # changed after the digest was signed
    rule_file([version(1), edited])
    assert ranking_rules.load().versions[1].status == "approval does not match the rules"
    assert ranking_rules.active().version == 1


def test_the_author_cannot_approve_their_own_version(rule_file):
    own = version(2, group_share_cap_percent=30)
    own["approval"]["approved_by"] = own["drafted_by"]["name"]
    rule_file([version(1), own])
    assert ranking_rules.load().versions[1].status == "approved by its own author"
    assert ranking_rules.active().version == 1


def test_a_version_applies_from_its_effective_time(rule_file, rohan_set):
    rule_file([version(1), version(2, effective="2026-12-01T00:00:00+05:30", group_share_cap_percent=30)])
    assert ranking_rules.active().version == 1
    assert ranking_rules.load().versions[1].status == "approved"
    clock.set_fixed(datetime(2026, 12, 1, 9, 0, tzinfo=clock.IST))
    assert ranking_rules.active().version == 2
    assert ranking_rules.active(at=datetime(2026, 11, 20, tzinfo=clock.IST)).version == 1


def test_an_edit_of_the_file_applies_without_a_restart(rule_file, rohan_set):
    rule_file([version(1)])
    assert ranking_rules.active().version == 1
    rule_file([version(1), version(2, group_share_cap_percent=30)])
    assert ranking_rules.active().version == 2


@pytest.mark.parametrize(
    "change, words",
    [
        ({"commission_weight": 1}, "money paid to the broker"),
        ({"payout_first": True}, "money paid to the broker"),
        ({"favourite_insurer": "TATA_AIG"}, "unknown rule"),
        ({"shortlist_lowest_count": 0}, "shortlist_lowest_count"),
        ({"current_insurer_first": "yes"}, "current_insurer_first"),
        ({"order_rest_by": "claims_paid"}, "order_rest_by"),
        ({"group_insurer_codes": ["NOT_ON_PANEL"]}, "NOT_ON_PANEL"),
    ],
)
def test_the_file_is_refused_when_a_rule_is_not_a_fact(rule_file, change, words):
    rule_file([version(1, **change)])
    with pytest.raises(ranking_rules.RankingRulesError) as refused:
        ranking_rules.load()
    assert words in str(refused.value)


def test_versions_must_go_up(rule_file):
    rule_file([version(2), version(1)])
    with pytest.raises(ranking_rules.RankingRulesError, match="version"):
        ranking_rules.load()


def test_a_broken_file_falls_back_to_the_neutral_built_in_order(rule_file, rohan_set, tmp_path):
    (tmp_path / "ranking_rules.json").write_text("{ not json", encoding="utf-8")
    active = ranking_rules.active()
    assert active.version == 0 and not active.approved and active.problem
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == SHIPPED_SHORTLIST


def test_no_approved_version_uses_the_built_in_order(rule_file, rohan_set):
    rule_file([version(1, approved=False, group_share_cap_percent=30)])
    active = ranking_rules.active()
    assert active.version == 0 and not active.approved
    assert "no approved version" in active.problem
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == SHIPPED_SHORTLIST


# ---------------------------------------------------------------- every decision is logged


def test_a_shortlist_logs_the_rule_version_and_why_each_insurer_is_shown(rohan_set):
    compare.shortlist(rohan_set, "HDFC_ERGO", also="TATA_AIG")
    [line] = log_lines()
    assert line["purpose"] == "shortlist" and line["renewal_id"] == 7 and line["quote_set_id"] == 41
    assert line["rule_version"] == 1 and line["rules_approved"] is True
    assert line["rule_sha256"] == shipped()["versions"][0]["approval"]["rules_sha256"]
    assert line["approved_by"] == "Compliance officer (sample)"
    shown = {row["insurer_code"]: row for row in line["shown"]}
    assert list(shown) == SHIPPED_SHORTLIST + ["TATA_AIG"]
    assert [r["code"] for r in shown["HDFC_ERGO"]["reasons"]] == ["current_insurer"]
    assert [r["code"] for r in shown["SBI_GENERAL"]["reasons"]] == ["lowest_premium"]
    assert [r["code"] for r in shown["TATA_AIG"]["reasons"]] == ["asked_by_owner"]
    assert all(r["text"] for row in line["shown"] for r in row["reasons"])
    assert [row["position"] for row in line["shown"]] == [1, 2, 3, 4, 5]
    assert shown["SBI_GENERAL"]["premium"] == int(next(q for q in rohan_set.quotes if q.insurer_code == "SBI_GENERAL").premium.total)


def test_an_order_logs_every_insurer_that_answered(rohan_set):
    compare.order(rohan_set, "HDFC_ERGO")
    [line] = log_lines()
    assert line["purpose"] == "order" and len(line["shown"]) == 10
    assert all(row["reasons"] for row in line["shown"])


def test_the_same_decision_is_logged_once(rohan_set):
    for _ in range(3):
        compare.shortlist(rohan_set, "HDFC_ERGO")
    assert len(log_lines()) == 1
    compare.shortlist(rohan_set, "HDFC_ERGO", also="TATA_AIG")
    assert len(log_lines()) == 2


def test_a_quote_set_never_stored_is_not_logged(renewal_record):
    quote_set = pricing.price_renewal(renewal_record(), today=TODAY)
    assert codes(compare.shortlist(quote_set, "HDFC_ERGO")) == SHIPPED_SHORTLIST
    assert log_lines() == []


def test_a_log_that_cannot_be_written_never_stops_a_card(rohan_set, monkeypatch, tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(ranking_rules, "log_path", lambda: blocker / "ranking_log.jsonl")
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == SHIPPED_SHORTLIST


def test_a_decision_made_under_the_built_in_order_says_so(rule_file, rohan_set):
    rule_file([version(1, approved=False)])
    compare.shortlist(rohan_set, "HDFC_ERGO")
    [line] = log_lines()
    assert line["rule_version"] == 0 and line["rules_approved"] is False and line["approved_by"] is None


async def test_the_prices_card_shows_the_same_four_and_its_decision_is_logged(make_renewal, conn):
    from app.engine.conversation import handle_inbound
    from app.engine.reminders import send_reminder
    from app.models import InboundMessage

    renewal = make_renewal()
    send_reminder(renewal["id"], "operator")
    await handle_inbound(renewal["id"], InboundMessage(kind="button", id="see_options", text=""))
    body = conn.execute("SELECT body FROM messages WHERE kind = 'list' ORDER BY id DESC LIMIT 1").fetchone()["body"]
    rows = [row["id"] for row in json.loads(body)["rows"] if row["id"].startswith("choose:")]
    assert [row.split("-", 2)[-1] for row in rows] == SHIPPED_SHORTLIST
    shortlists = [entry for entry in log_lines() if entry["purpose"] == "shortlist"]
    assert shortlists and {entry["renewal_id"] for entry in shortlists} == {renewal["id"]}
    assert [row["insurer_code"] for row in shortlists[0]["shown"]] == SHIPPED_SHORTLIST


# ---------------------------------------------------------------- the approval record for the console


def test_the_rules_endpoint_shows_who_approved_which_version(client, rule_file):
    rule_file([version(1), version(2, approved=False, group_share_cap_percent=30)])
    body = client.get("/api/ranking/rules").json()
    assert body["active"]["version"] == 1 and body["active"]["approved"] is True
    first, second = body["versions"]
    assert first["status"] == "approved" and first["approval"]["approved_by"] == "Compliance officer (sample)"
    assert first["approval"]["role"] == "Principal Officer (sample)" and first["in_force"] is True
    assert second["status"] == "draft" and second["approval"] is None and second["in_force"] is False
    assert first["rules"]["shortlist_lowest_count"] == 3


def test_the_rules_endpoint_is_behind_the_access_gate(client, monkeypatch):
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    assert client.get("/api/ranking/rules").status_code == 401


def test_the_rules_endpoint_reports_a_broken_file(client, rule_file, tmp_path):
    (tmp_path / "ranking_rules.json").write_text("{ not json", encoding="utf-8")
    body = client.get("/api/ranking/rules").json()
    assert body["active"]["version"] == 0 and body["problem"]
    assert body["versions"] == []


def test_the_ranking_routes_are_read_only(client):
    assert client.post("/api/ranking/rules").status_code == 405


def test_the_compare_module_still_takes_no_money_input():
    # The design test in test_compare.py checks the signatures; this one checks the rule file's own words.
    text = ranking_rules.RULES_FILE.read_text(encoding="utf-8").lower()
    for word in ("commission", "payout", "brokerage", "incentive"):
        assert word not in json.dumps(shipped()["versions"]).lower(), word
    assert "rules decide" in text or "only thing" in text


def test_version_effective_times_are_india_time_aware(rule_file):
    rule_file([version(1, effective="2026-11-01T00:00:00")])
    with pytest.raises(ranking_rules.RankingRulesError, match="effective_from"):
        ranking_rules.load()


def test_a_day_before_the_first_version_uses_the_built_in_order(rule_file):
    rule_file([version(1, effective="2026-11-26T00:00:00+05:30")])
    active = ranking_rules.active()
    assert active.version == 0 and "no approved version" in active.problem
    assert ranking_rules.active(at=clock.now() + timedelta(days=1)).version == 1


# ---------------------------------------------------------------- gate findings (RR-71 review)


def test_a_reused_quote_set_id_with_a_new_created_at_is_written_again(rohan_set):
    """A demo reset rebuilds the database in the same process and reuses quote-set ids 1..N."""
    compare.shortlist(rohan_set, "HDFC_ERGO")
    rebuilt = rohan_set.model_copy(update={"created_at": clock.now() + timedelta(minutes=5)})
    compare.shortlist(rebuilt, "HDFC_ERGO")
    lines = log_lines()
    assert len(lines) == 2
    assert [line["quote_set_id"] for line in lines] == [41, 41]
    assert lines[0]["quote_set_created_at"] != lines[1]["quote_set_created_at"]
    assert lines[1]["quote_set_created_at"] == clock.iso(rebuilt.created_at)


def test_a_rebuilt_database_clears_the_logged_cache(rohan_set):
    other = rohan_set.model_copy(update={"id": 42})
    compare.shortlist(rohan_set, "HDFC_ERGO")
    compare.shortlist(other, "HDFC_ERGO")
    assert ranking_rules.logged_count() == 2
    compare.shortlist(rohan_set.model_copy(update={"created_at": clock.now() + timedelta(minutes=5)}), "HDFC_ERGO")
    assert ranking_rules.logged_count() == 1  # the old database's keys are gone


def test_forget_logged_lets_the_same_decision_be_written_again(rohan_set):
    compare.shortlist(rohan_set, "HDFC_ERGO")
    ranking_rules.forget_logged()
    assert ranking_rules.logged_count() == 0
    compare.shortlist(rohan_set, "HDFC_ERGO")
    assert len(log_lines()) == 2


@pytest.mark.parametrize(
    "approver",
    [
        "Operations  lead (sample)",
        "Operations lead (sample).",
        " OPERATIONS LEAD (SAMPLE) ",
        "Operations\tlead (sample)!",
        "operations lead (sample)...",
    ],
)
def test_the_author_cannot_approve_under_a_respelling_of_their_name(rule_file, approver):
    own = version(2, group_share_cap_percent=30)
    own["approval"]["approved_by"] = approver
    rule_file([version(1), own])
    assert ranking_rules.load().versions[1].status == "approved by its own author"
    assert ranking_rules.active().version == 1


def test_the_doc_says_what_the_digest_proves_and_does_not():
    text = (ranking_rules.RULES_FILE.parent.parent.parent / "docs" / "ranking-rules.md").read_text(encoding="utf-8")
    assert "What `rules_sha256` proves" in text
    assert "does not prove who approved" in text


# ---------------------------------------------------------------- review finding: the next-best row is not on the card text yet


def test_the_next_best_row_is_a_known_limitation_on_the_record(client, rule_file):
    rule_file([version(1, group_insurer_codes=["SBI_GENERAL"])])
    body = client.get("/api/ranking/rules").json()
    [entry] = body["versions"]
    limits = " ".join(entry["known_limitations"])
    assert "next-best" in limits and "card" in limits and "does not explain" in limits
    assert body["known_limitations"] == entry["known_limitations"]  # the version in force


def test_a_version_naming_no_group_insurer_has_no_known_limitation(client):
    body = client.get("/api/ranking/rules").json()
    assert body["versions"][0]["known_limitations"] == [] and body["known_limitations"] == []


def test_the_shipped_file_states_the_known_limitation():
    about = shipped()["_about"]
    assert "known limitation" in about.lower() and "next-best" in about


@pytest.mark.parametrize("change", [{"shortlist_lowest_count": 2}, {"current_insurer_first": False}])
async def test_the_prices_card_never_misstates_its_rule(make_renewal, conn, rule_file, change):
    """The reviewer's reproduction: v1 plus an approved v2 that changes the count or the order, through the real card."""
    from app.engine.conversation import handle_inbound
    from app.engine.reminders import send_reminder
    from app.models import InboundMessage

    rule_file([version(1), version(2, **change)])
    renewal = make_renewal()
    send_reminder(renewal["id"], "operator")
    await handle_inbound(renewal["id"], InboundMessage(kind="button", id="see_options", text=""))
    body = json.loads(conn.execute("SELECT body FROM messages WHERE kind = 'list' ORDER BY id DESC LIMIT 1").fetchone()["body"])
    rows = [row["id"].split("-", 2)[-1] for row in body["rows"] if row["id"].startswith("choose:")]
    assert rows == SHIPPED_SHORTLIST  # the current insurer, then the three lowest: what the footer says
    assert "your current insurer, then the three lowest premiums" in body["text"]
    assert f"showing {len(rows)} of 10" in body["text"]


# ---------------------------------------------------------------- gate finding: invisible and look-alike characters


@pytest.mark.parametrize(
    "approver",
    [
        "Operations lead (sample)​",        # zero-width space
        "Operations lead (sample)‍",        # zero-width joiner
        "﻿Operations lead (sample)",        # byte-order mark
        "Opera­tions lead (sample)",        # soft hyphen
        "Operations⁠ lead (sample)",        # word joiner
        "Οperations lead (sample)",         # Greek capital omicron for O
        "Operations leаd (sample)",         # Cyrillic a
        "Opеrations lead (sаmple)",    # Cyrillic e and a
        "Ｏperations lead (sample)",         # fullwidth O
        "Operations lead (sample)",         # no-break space
    ],
)
def test_the_author_cannot_approve_with_invisible_or_look_alike_characters(rule_file, approver):
    own = version(2, group_share_cap_percent=30)
    own["approval"]["approved_by"] = approver
    rule_file([version(1), own])
    assert ranking_rules.load().versions[1].status == "approved by its own author"
    assert ranking_rules.active().version == 1


def test_a_different_person_with_an_accented_name_still_approves(rule_file):
    other = version(2, group_share_cap_percent=30)
    other["approval"]["approved_by"] = "Compliance officer Zoë (sample)"
    rule_file([version(1), other])
    assert ranking_rules.load().versions[1].status == "approved"
