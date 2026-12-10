"""RR-137 (R2-1): replies and taps got slower with every answer in a chat, and one slow turn blocked the server.

The causes, each bounded here by counting work, never by timing it:

* ``get_settings()`` was called hundreds of times a turn, and every call resolved and checked the
  tenant's four data files and read the NCB windows file again;
* the stop guard's figure check (``stopguard.figures_not_in_system``) ran the full figure check
  (``grounding.verify``) over every stored assistant message of the chat, before and after each send;
* the turn's database work ran on the event loop, so ``/healthz``, the console and every other chat
  waited for it.

What must not change: a changed setting takes effect at once, settings are never shared across
tenants, and the stop guard finds exactly what it found before. Synthetic data only; no key, no network.
"""

from __future__ import annotations

import threading
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from app import clock, config, db, seed, tenancy
from app.ai import grounding
from app.engine import conversation, stopguard
from tests.test_rr25_stop_conditions import quote_call, store_out

ROHAN_REGISTRATION = "DL3CAB1234"  # the synthetic lead owner of the demo book
QUESTIONS = (
    "why is SBI General cheaper, what do I lose?",
    "which one should I take?",
    "what is my NCB now?",
    "can you give me a discount?",
)


# ------------------------------------------------------------------ counting the work of a turn


class TurnWork:
    """Counts, per request, the full figure checks and the settings files touched on disk."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.counts: Counter[str] = Counter()
        verify, is_file, read_text = grounding.verify, Path.is_file, Path.read_text

        def counted_verify(*args: Any, **kwargs: Any) -> Any:
            self.counts["figure_checks"] += 1
            return verify(*args, **kwargs)

        def counted_is_file(path: Path) -> bool:
            if tenancy.DATA_DIR in Path(path).parents:
                self.counts["settings_file_reads"] += 1
            return is_file(path)

        def counted_read_text(path: Path, *args: Any, **kwargs: Any) -> str:
            if Path(path).name == "ncb_windows.json":
                self.counts["settings_file_reads"] += 1
            return read_text(path, *args, **kwargs)

        monkeypatch.setattr(grounding, "verify", counted_verify)
        monkeypatch.setattr(Path, "is_file", counted_is_file)
        monkeypatch.setattr(Path, "read_text", counted_read_text)

    def turn(self, client: Any, renewal_id: int, kind: str, value: str) -> Counter[str]:
        data = {"kind": "text", "text": value} if kind == "text" else {"kind": kind, "id": value}
        self.counts.clear()
        response = client.post(f"/api/sim/conversations/{renewal_id}/inbound", json=data)
        assert response.status_code == 200, response.text
        return Counter(self.counts)


def _rohan(client: Any) -> int:
    seed.reset()
    book = client.get("/api/console/renewals").json()
    renewal_id = next(
        row["id"] for row in book["rows"] if row["registration"] == ROHAN_REGISTRATION and not row["is_sample_history"]
    )
    assert client.post(f"/api/console/renewals/{renewal_id}/remind").json().get("sent")
    return renewal_id


def test_the_work_of_a_turn_does_not_grow_with_the_answers_in_the_chat(client, monkeypatch) -> None:
    """The ticket's repro: a tap, the four questions three times over, then a tap. Late turns cost what early ones did."""
    monkeypatch.setenv("RENEWALS_LLM", "simulated")
    renewal_id = _rohan(client)
    work = TurnWork(monkeypatch)

    first_tap = work.turn(client, renewal_id, "button", "see_options")
    rounds = [[work.turn(client, renewal_id, "text", question) for question in QUESTIONS] for _ in range(3)]
    late_tap = work.turn(client, renewal_id, "button", "see_options")

    for index, question in enumerate(QUESTIONS):
        first, last = rounds[0][index]["figure_checks"], rounds[2][index]["figure_checks"]
        assert last <= first, f"{question!r}: {last} figure checks after twelve answers, {first} the first time"
    # A tap is answered by a fixed card: after twelve answers it checks no more than the first tap did.
    assert late_tap["figure_checks"] <= first_tap["figure_checks"]
    # The settings are not read from disk again on every call (it was thousands of reads a turn).
    for counts in [first_tap, *rounds[1], *rounds[2], late_tap]:
        assert counts["settings_file_reads"] == 0, counts


def test_the_stop_guard_checks_each_assistant_message_once(conn, make_renewal, monkeypatch) -> None:
    """Before and after every send the figure check ran over the whole chat; now only a message not checked before."""
    renewal = make_renewal()
    for index in range(10):
        store_out(conn, renewal["id"], f"Answer {index}: HDFC ERGO is ₹12,345.", answered_by="simulated",
                  tool_calls=quote_call())
    work = TurnWork(monkeypatch)
    assert stopguard.figures_not_in_system(conn, renewal["id"]) == []
    assert work.counts["figure_checks"] == 10  # the first read checks every message
    work.counts.clear()
    for _ in range(4):  # refusal and after_send of two sends
        assert stopguard.figures_not_in_system(conn, renewal["id"]) == []
    assert work.counts["figure_checks"] == 0
    store_out(conn, renewal["id"], "HDFC ERGO is still ₹12,345.", answered_by="simulated")
    assert stopguard.figures_not_in_system(conn, renewal["id"]) == []
    assert work.counts["figure_checks"] == 1  # only the new message


# ------------------------------------------------------------------ the stop guard still finds what it found


def test_the_stop_guard_still_finds_a_figure_after_its_support_is_deleted(conn, make_renewal) -> None:
    renewal = make_renewal()
    support = store_out(conn, renewal["id"], "Here are the prices.", tool_calls=quote_call())
    said = store_out(conn, renewal["id"], "HDFC ERGO is ₹12,345.", answered_by="simulated")
    assert stopguard.figures_not_in_system(conn, renewal["id"]) == []  # remembered as clean
    conn.execute("DELETE FROM messages WHERE id = ?", (support,))
    (finding,) = stopguard.figures_not_in_system(conn, renewal["id"])
    assert finding.condition == "figure_mismatch"
    assert finding.evidence == ({"table": "messages", "id": said, "renewal_id": renewal["id"]},)


def test_the_stop_guard_still_finds_a_figure_written_over_a_checked_message(conn, make_renewal) -> None:
    renewal = make_renewal()
    said = store_out(conn, renewal["id"], "HDFC ERGO is ₹12,345.", answered_by="simulated", tool_calls=quote_call())
    assert stopguard.figures_not_in_system(conn, renewal["id"]) == []
    conn.execute("UPDATE messages SET body = ? WHERE id = ?", (db.to_json({"text": "HDFC ERGO is ₹99,999."}), said))
    (finding,) = stopguard.figures_not_in_system(conn, renewal["id"])
    assert '"₹99,999"' in finding.detail
    # The same figure in a tool result changed under it is found too.
    other = make_renewal()
    said = store_out(conn, other["id"], "HDFC ERGO is ₹12,345.", answered_by="simulated", tool_calls=quote_call())
    assert stopguard.figures_not_in_system(conn, other["id"]) == []
    conn.execute("UPDATE messages SET tool_calls = ? WHERE id = ?", (db.to_json(quote_call(23456)), said))
    (finding,) = stopguard.figures_not_in_system(conn, other["id"])
    assert finding.evidence[0]["id"] == said


def test_the_stop_guard_finds_the_same_over_the_demo_book_remembered_or_not(client) -> None:
    """The whole seeded book, read cold and then from remembered verdicts, gives the same findings."""
    seed.reset()
    conn = db.connect()
    try:
        bad = conn.execute("SELECT renewal_id FROM messages WHERE answered_by = 'simulated' LIMIT 1").fetchone()
        assert bad is not None, "the demo book has assistant messages"
        store_out(conn, int(bad[0]), "That cover is ₹98,765.", answered_by="simulated")
        stopguard.clear_figure_verdicts()
        cold = stopguard.figures_not_in_system(conn)
        warm = stopguard.figures_not_in_system(conn)
        assert cold == warm
        assert any("₹98,765" in finding.detail for finding in cold)
    finally:
        conn.close()


# ------------------------------------------------------------------ settings: remembered, and still current


def test_a_changed_setting_takes_effect_on_the_next_call(monkeypatch) -> None:
    first = config.get_settings()
    assert config.get_settings() is first  # nothing changed: the same read is returned
    monkeypatch.setenv("RENEWALS_PARTNER_NAME", "Sample Broker One")
    assert config.get_settings().partner_name == "Sample Broker One"
    monkeypatch.setenv("RENEWALS_PARTNER_NAME", "Sample Broker Two")
    assert config.get_settings().partner_name == "Sample Broker Two"
    monkeypatch.setenv("RENEWALS_REMINDER_CAP", "2")
    assert config.get_settings().reminder_cap == 2
    monkeypatch.setenv("RENEWALS_USD_INR", "90")  # read by its own helper, not _text
    assert config.get_settings().usd_inr == 90.0
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    assert config.get_settings().has_api_key is True
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert config.get_settings().has_api_key is False
    monkeypatch.setenv("RENEWALS_REMINDER_CAP", "many")
    with pytest.raises(config.ConfigError):
        config.get_settings()
    monkeypatch.delenv("RENEWALS_REMINDER_CAP")
    monkeypatch.delenv("RENEWALS_PARTNER_NAME")
    assert config.get_settings().partner_name == first.partner_name


def test_the_remembered_settings_never_hold_the_key(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    config.get_settings()
    remembered = repr(config._settings_memo)
    assert "test-placeholder" not in remembered


def test_settings_are_never_shared_across_tenants(monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_SECRET", "a-test-secret")
    seen = {}
    for _ in range(2):  # the second pass is served from what was remembered
        for tenant_id in tenancy.configured_tenant_ids():
            with tenancy.tenant_scope(tenant_id):
                settings = config.get_settings()
            assert settings.tenant_id == tenant_id
            assert settings.insurer_panel_path == tenancy.tenant_config(tenant_id).insurer_panel_path
            seen.setdefault(tenant_id, set()).add((settings.partner_name, settings.secret, settings.db_path))
    assert all(len(values) == 1 for values in seen.values())
    assert len({next(iter(values)) for values in seen.values()}) == len(seen)


def test_a_pinned_tenant_and_a_changed_registry_entry_are_read_again(monkeypatch) -> None:
    assert config.get_settings().tenant_id == "demo"
    monkeypatch.setenv("RENEWALS_TENANT_ID", "cedar-auto")
    assert config.get_settings().tenant_id == "cedar-auto"
    monkeypatch.delenv("RENEWALS_TENANT_ID")
    registry = tenancy._registry()
    changed = {**registry, "tenants": {**registry["tenants"], "demo": {**registry["tenants"]["demo"],
                                                                       "brand_name": "Sample Brand"}}}
    monkeypatch.setattr(tenancy, "_registry", lambda: changed)
    assert config.get_settings().brand_name == "Sample Brand"


def test_a_missing_tenant_data_file_is_still_refused(monkeypatch) -> None:
    registry = tenancy._registry()
    changed = {**registry, "tenants": {**registry["tenants"], "demo": {**registry["tenants"]["demo"],
                                                                       "dealers": "no-such-file.json"}}}
    monkeypatch.setattr(tenancy, "_registry", lambda: changed)
    with pytest.raises(ValueError):
        tenancy.tenant_config("demo")


# ------------------------------------------------------------------ one turn does not hold up the server


def test_a_long_turn_does_not_hold_up_healthz(client, monkeypatch) -> None:
    """While one owner's turn is busy in code, /healthz is still answered."""
    monkeypatch.setenv("RENEWALS_LLM", "simulated")
    renewal_id = _rohan(client)
    entered, release, busy = threading.Event(), threading.Event(), threading.Event()
    before = conversation._before_the_assistant

    def busy_turn(*args: Any, **kwargs: Any) -> Any:
        busy.set()
        entered.set()
        release.wait(timeout=15)  # a turn busy in code; never longer than this, so a failure cannot hang the suite
        busy.clear()
        return before(*args, **kwargs)

    monkeypatch.setattr(conversation, "_before_the_assistant", busy_turn)
    answers: list[Any] = []

    def owner() -> None:
        answers.append(client.post(f"/api/sim/conversations/{renewal_id}/inbound",
                                   json={"kind": "text", "text": QUESTIONS[0]}))

    thread = threading.Thread(target=owner)
    thread.start()
    try:
        assert entered.wait(timeout=15)
        health = client.get("/healthz")
        held_while_answered = busy.is_set()  # the turn was still busy when /healthz answered
    finally:
        release.set()
        thread.join(timeout=30)
    assert health.status_code == 200
    assert held_while_answered, "/healthz waited for the owner's turn to finish"
    assert answers and answers[0].status_code == 200
    assert any(message["direction"] == "out" for message in answers[0].json())
