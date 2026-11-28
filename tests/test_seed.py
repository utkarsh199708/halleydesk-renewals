"""The seeder and the demo reset (RR-11, PRD 13, D-26, FR-47).

Every test runs with no key and no network. Seeding drives the real engine under a fixed clock
and must never reach Claude; one test makes that an error.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from urllib.parse import urlparse

import pytest

from app import audit, clock, db, runtime, security, seed

EXCLUDED_INSURER_DIGEST = "0fb7124a0f14c68a22b8a801ce8cf21e40860174173c2eb474c1ce72eb20f2c0"

FUNNEL = ("reminder_sent", "owner_replied", "quotes_shown", "insurer_chosen", "payment_confirmed", "policy_issued")

# name -> (state, window at reset) from PRD section 13
CAST = {
    "Rohan Mehta": ("due", "never"),
    "Ananya Deshpande": ("reminded", "never"),
    "Kabir Sample": ("reminded", "never"),
    "Arjun Demo": ("quotes_shown", "open"),
    "Meera Example": ("issued", "closed"),
    "Dev Placeholder": ("payment_pending", "closed"),
    "Isha Specimen": ("engaged", "closed"),
    "Nikhil Fixture": ("reminded", "never"),
    "Vikram Mock": ("quotes_shown", "closed"),
    "Leela Synthetic": ("due", "never"),
    "Om Template": ("issued", "closed"),
    "Farah Testcase": ("closed", "closed"),
}
REMINDERS = {"Rohan Mehta": 0, "Ananya Deshpande": 3, "Kabir Sample": 5, "Leela Synthetic": 0}

MOBILE = re.compile(r"^\+9100000001\d{2}$")
EMAIL = re.compile(r"^[a-z0-9._+-]+@example\.com$")
POLICY_NUMBER = re.compile(r"^DEMO-[A-Z_]+-\d{4}-\d{6}$")
PAYMENT_REF = re.compile(r"^DEMO-PAY-[0-9A-F]{6}$")


@pytest.fixture
def seeded(conn):
    """The demo after one reset; returns the reset summary."""
    return seed.reset()


def by_name(conn) -> dict[str, dict]:
    return {row["owner_name"]: dict(row) for row in conn.execute("SELECT * FROM renewals")}


def funnel_counts(conn) -> dict[str, int]:
    return {action: len(audit.list(conn, action=action)) for action in FUNNEL}


# --------------------------------------------------------------------------


def test_seeding_never_builds_the_claude_assistant(conn, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-value-not-a-key")
    import app.ai as ai

    def forbidden(*args, **kwargs):
        raise AssertionError("seeding asked for the live assistant")

    monkeypatch.setattr(ai, "get_assistant", forbidden)
    try:
        import app.ai.agent as agent
    except ImportError:
        agent = None
    if agent is not None:
        monkeypatch.setattr(agent.ClaudeAssistant, "__init__", forbidden)
    assert seed.reset()["renewals"] == 60
    assert not [row for row in audit.list(conn, action="assistant_fallback")]


def test_sixty_renewals_and_the_cast_states_and_windows(conn, seeded) -> None:
    assert seeded["renewals"] == 60 and seeded["cast"] == 12 and seeded["background"] == 48
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 60
    assert conn.execute("SELECT COUNT(*) FROM renewals WHERE is_sample_history = 1").fetchone()[0] == 48
    renewals = by_name(conn)
    reset_at = clock.now()
    for name, (state, window) in CAST.items():
        row = renewals[name]
        assert row["state"] == state, name
        assert row["is_sample_history"] == 0, name
        expires = clock.parse(row["window_expires_at"])
        if window == "never":
            assert expires is None, name
        elif window == "open":
            assert expires == reset_at + timedelta(hours=21), name
        else:
            assert expires == reset_at - timedelta(hours=2), name
    for name, count in REMINDERS.items():
        assert renewals[name]["reminders_sent"] == count, name
    assert renewals["Farah Testcase"]["closed_reason"] == "sold"


def test_the_named_cast_facts(conn, seeded) -> None:
    renewals = by_name(conn)
    rohan = renewals["Rohan Mehta"]
    assert rohan["state"] == "due" and rohan["reminders_sent"] == 0 and rohan["last_reminder_at"] is None
    assert json.loads(rohan["record"])["vehicle"]["registration_number"] == "DL3CAB1234"

    isha = renewals["Isha Specimen"]
    assert isha["opted_out_at"] and isha["opt_out_text"] == "STOP"
    leela = renewals["Leela Synthetic"]
    assert not leela["consent_opted_in"] and leela["state"] == "due"
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (leela["id"],)).fetchone()[0] == 0

    arjun = renewals["Arjun Demo"]
    assert arjun["handled_by"] == "operator" and arjun["handoff_reason"]
    assert clock.parse(arjun["handoff_at"]) == clock.now() - timedelta(hours=3)

    kabir = renewals["Kabir Sample"]
    assert [m["template_name"] for m in conn.execute(
        "SELECT template_name FROM messages WHERE renewal_id = ? ORDER BY id", (kabir["id"],))][-1] == "renewal_lapsed"

    dev = renewals["Dev Placeholder"]
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (dev["id"],)).fetchone())
    assert payment["status"] == "pending" and dev["scenario"] == "fail_first_payment"
    link = [dict(m) for m in conn.execute(
        "SELECT * FROM messages WHERE renewal_id = ? AND kind = 'link_button'", (dev["id"],))]
    assert len(link) == 1
    url = json.loads(link[0]["body"])["link_url"]
    assert security.verify_row_token(urlparse(url).path.rsplit("/", 1)[-1], payment["created_at"])["payment_id"] == payment["id"]

    for name in ("Meera Example", "Om Template"):
        row = renewals[name]
        policy = conn.execute("SELECT * FROM policies WHERE renewal_id = ?", (row["id"],)).fetchone()
        assert policy is not None
        assert row["chosen_quote_id"].endswith("-" + json.loads(row["record"])["policy"]["insurer_code"])
    om = json.loads(renewals["Om Template"]["record"])
    assert om["policy"]["cover_type"] == "own_damage"


def test_every_cast_message_was_stored_by_the_engine(conn, seeded) -> None:
    renewals = by_name(conn)
    for name in CAST:
        renewal_id = renewals[name]["id"]
        outbound = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND direction = 'out'", (renewal_id,)).fetchone()[0]
        audited = len(audit.list(conn, renewal_id, action="message_out"))
        assert outbound == audited, name
    # The fixed wording of the cards is the engine's, so no message is written by hand.
    sent = [row["answered_by"] for row in conn.execute("SELECT answered_by FROM messages WHERE direction = 'out'")]
    assert "model" not in sent
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id IN"
                        " (SELECT id FROM renewals WHERE is_sample_history = 1)").fetchone()[0] == 0


def test_background_rows_have_events_only_and_the_funnel_narrows(conn, seeded) -> None:
    rows = [dict(row) for row in conn.execute("SELECT * FROM renewals WHERE is_sample_history = 1")]
    ids = [row["id"] for row in rows]
    assert len(ids) == 48
    marks = ",".join("?" for _ in ids)
    for table in ("messages", "payments", "policies"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE renewal_id IN ({marks})", ids).fetchone()[0] == 0

    counts = {action: set() for action in FUNNEL}
    for item in audit.list(conn):
        if item["renewal_id"] in ids and item["action"] in counts:
            counts[item["action"]].add(item["renewal_id"])
    reminded, replied, shown, chosen, paid, issued = (len(counts[action]) for action in FUNNEL)
    assert reminded == 48
    assert reminded >= replied >= shown >= chosen >= paid == issued == 21

    for item in audit.list(conn, action="insurer_chosen"):
        assert set(item["detail"]) == {"quote_id", "insurer_code", "current_insurer_code", "premium"}
        assert item["detail"]["premium"] > 0
    for item in audit.list(conn, action="quotes_shown"):
        assert set(item["detail"]) == {"quote_set_id", "via"}
    for item in audit.list(conn, action="policy_issued"):
        assert set(item["detail"]) == {"policy_id", "policy_number", "insurer_code"}
    for item in audit.list(conn, action="reminder_sent"):
        assert set(item["detail"]) == {"step", "template"}
    states = {row["state"] for row in rows}
    assert states <= {"reminded", "engaged", "quotes_shown", "insurer_chosen", "issued"}
    # Nothing is written in the future.
    assert max(item["at"] for item in audit.list(conn)) <= clock.iso(clock.now() + timedelta(seconds=2))


def test_two_resets_give_the_same_book(conn) -> None:
    def snapshot() -> dict:
        rows = [
            {key: row[key] for key in ("id", "v2_renewal_id", "state", "closed_reason", "owner_name", "mobile",
                                       "dealer_code", "consent_opted_in", "handled_by", "reminders_sent",
                                       "is_sample_history", "scenario", "language")}
            | {"window_open": (clock.parse(row["window_expires_at"]) or clock.now()) > clock.now(),
               "window_set": row["window_expires_at"] is not None,
               "opted_out": row["opted_out_at"] is not None}
            for row in conn.execute("SELECT * FROM renewals ORDER BY id")
        ]
        counts = funnel_counts(conn)
        counts["messages"] = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        counts["payments"] = conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0]
        counts["policies"] = conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0]
        return {"rows": rows, "counts": counts}

    seed.reset()
    first = snapshot()
    seed.reset()
    assert snapshot() == first
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 60
    assert len(audit.list(conn, action="demo_reset")) == 1  # the table was emptied in between


def test_the_reset_audit_row_is_last_and_the_clock_is_put_back(conn) -> None:
    held = clock.now()
    seed.reset()
    assert clock.is_fixed() and clock.now() == held
    rows = audit.list(conn)
    last = rows[-1]
    assert last["action"] == "demo_reset" and last["renewal_id"] is None
    assert all(clock.parse(item["at"]) < clock.parse(last["at"]) for item in rows[:-1])
    assert max(range(len(rows)), key=lambda i: clock.parse(rows[i]["at"])) == len(rows) - 1

    clock.reset()
    seed.reset()
    assert not clock.is_fixed()


def test_the_demo_reset_route_clears_runtime_values(client, conn) -> None:
    seed.seed_if_empty()
    runtime.set(conn, "baseline_tat", "3 days")
    response = client.post("/api/demo/reset")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True and body["renewals"] == 60
    assert runtime.get(conn, "baseline_tat") is None
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 60


def test_seed_if_empty_builds_once(conn) -> None:
    assert seed.seed_if_empty() is True
    assert seed.seed_if_empty() is False
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 60
    assert len(audit.list(conn, action="demo_reset")) == 1


def test_everything_seeded_looks_synthetic(conn, seeded) -> None:
    for row in conn.execute("SELECT mobile, record FROM renewals"):
        record = json.loads(row["record"])
        assert MOBILE.match(row["mobile"])
        assert EMAIL.match(record["customer"]["email"])
        assert POLICY_NUMBER.match(record["policy"]["policy_number"])
    for row in conn.execute("SELECT policy_number FROM policies"):
        assert POLICY_NUMBER.match(row["policy_number"])
    for item in audit.list(conn, action="policy_issued"):
        assert POLICY_NUMBER.match(item["detail"]["policy_number"])
    for item in audit.list(conn, action="payment_confirmed"):
        assert PAYMENT_REF.match(item["detail"]["provider_ref"])
    for row in conn.execute("SELECT provider_ref FROM payments WHERE provider_ref IS NOT NULL"):
        assert PAYMENT_REF.match(row["provider_ref"])
    serials = [item["detail"]["policy_number"] for item in audit.list(conn, action="policy_issued")]
    assert len(serials) == len(set(serials))
    bodies = json.dumps([dict(row) for row in conn.execute("SELECT body FROM messages")], ensure_ascii=False).lower()
    tokens = set(re.findall(r"[a-z]+", bodies))
    # The excluded insurer is checked by its SHA-256 digest (as in test_hygiene.py), so its name is never written here.
    assert EXCLUDED_INSURER_DIGEST not in {hashlib.sha256(token.encode()).hexdigest() for token in tokens}
