"""The journey state machine (PRD 11.5, rule R-2): app.engine.state and app.engine.registry."""

from __future__ import annotations

import pytest

from app import audit, db
from app.engine import registry, state
from app.engine.state import IllegalTransition

# A complete detail for every event, so that a sweep fails for the pair and for nothing else.
DETAIL = {
    "reminder_sent": {"step": 1, "template": "renewal_first"},
    "inbound": {"kind": "text"},
    "options_shown": {"quote_set_id": 1, "via": "tap"},
    "choose": {"quote_id": "q-1-SBI_GENERAL", "insurer_code": "SBI_GENERAL", "current_insurer_code": "HDFC_ERGO", "premium": 14948},
    "confirm_pay": {"payment_id": 1},
    "change": {},
    "reprice": {"payment_id": 1},
    "paid": {},
    "failed": {},
    "issued": {},
    "close": {"reason": "sold"},
}


def _state(conn, renewal_id: int) -> str:
    return conn.execute("SELECT state FROM renewals WHERE id = ?", (renewal_id,)).fetchone()["state"]


def _rejections(conn, renewal_id: int) -> list[dict]:
    return audit.list(conn, renewal_id, action=state.REJECTED_ACTION)


def _paid_payment(conn, renewal_id: int) -> int:
    """A quote set and a paid payment for the renewal, written straight into the tables."""
    set_id = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal_id, "2026-12-02T10:00:00+05:30", "2026-11-25T10:00:00+05:30"),
    ).lastrowid
    return conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, provider_ref)"
        " VALUES (?, ?, ?, 'SBI_GENERAL', 14948, 'paid', 'DEMO-PAY-0A1B2C')",
        (renewal_id, set_id, f"q-{set_id}-SBI_GENERAL"),
    ).lastrowid


# ------------------------------------------------------------------ the table


def test_the_table_holds_the_moves_of_the_prd() -> None:
    expected = {
        ("due", "reminder_sent"): "reminded",
        ("reminded", "inbound"): "engaged",
        ("engaged", "options_shown"): "quotes_shown",
        ("quotes_shown", "choose"): "insurer_chosen",
        ("insurer_chosen", "confirm_pay"): "payment_pending",
        ("insurer_chosen", "change"): "quotes_shown",
        ("payment_pending", "paid"): "paid",
        ("payment_pending", "failed"): "payment_pending",
        ("paid", "issued"): "issued",
    }
    for pair, target in expected.items():
        assert state.TABLE[pair] == target
    for open_state in ("due", "reminded", "engaged", "quotes_shown", "insurer_chosen", "payment_pending"):
        assert state.TABLE[(open_state, "close")] == "closed"
    # The rows added to the PRD's table: an owner who writes before any reminder, and (RR-13, FR-14) the
    # move back to the prices from a payment link that ran out with its price hold.
    extra = set(state.TABLE) - set(expected) - {(s, "close") for s in state.OPEN_STATES}
    assert extra == {("due", "inbound"), ("payment_pending", "reprice")}
    assert state.TABLE[("payment_pending", "reprice")] == "quotes_shown" and state.ACTORS_FOR["reprice"] == ("owner",)
    assert set(state.TABLE.values()) <= set(db.STATES)


def test_every_pair_outside_the_table_is_rejected_and_audited(conn, make_renewal) -> None:
    """The sweep of the acceptance check: every state with every event, and with an unknown event."""
    renewal = make_renewal()
    swept = 0
    for current in db.STATES:
        for event in (*state.EVENTS, "teleport"):
            if (current, event) in state.TABLE:
                continue
            conn.execute("UPDATE renewals SET state = ? WHERE id = ?", (current, renewal["id"]))
            before = len(_rejections(conn, renewal["id"]))
            actor = state.ACTORS_FOR.get(event, ("owner",))[0]
            with pytest.raises(IllegalTransition) as caught:
                state.transition(conn, renewal["id"], event, actor, DETAIL.get(event))
            assert (caught.value.state, caught.value.event) == (current, event)
            assert _state(conn, renewal["id"]) == current, f"{current} + {event} changed the state"
            rows = _rejections(conn, renewal["id"])
            assert len(rows) == before + 1
            assert rows[-1]["detail"]["state"] == current and rows[-1]["detail"]["event"] == event
            swept += 1
    assert swept == len(db.STATES) * (len(state.EVENTS) + 1) - len(state.TABLE)
    assert swept > 70


@pytest.mark.parametrize("pair", sorted(state.TABLE))
def test_every_pair_in_the_table_moves_and_leaves_its_audit_row(conn, make_renewal, pair) -> None:
    current, event = pair
    renewal = make_renewal(state=current)
    if event in ("paid", "issued"):
        payment_id = _paid_payment(conn, renewal["id"])
        if event == "issued":
            conn.execute(
                "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at)"
                " VALUES (?, ?, 'DEMO-SBI_GENERAL-2026-000101', '{}', '2026-11-25T10:00:00+05:30')",
                (renewal["id"], payment_id),
            )
    actor = state.ACTORS_FOR[event][0]
    target = state.transition(conn, renewal["id"], event, actor, DETAIL[event])

    assert target == state.TABLE[pair] == _state(conn, renewal["id"])
    action, keys = state.AUDIT_FOR[event]
    if action is None:
        assert audit.list(conn, renewal["id"]) == []  # the payment and policy code writes those rows
    else:
        (row,) = audit.list(conn, renewal["id"], action=action)
        assert row["actor"] == actor
        assert set(keys) <= set(row["detail"]) and row["detail"] == DETAIL[event]
    assert _rejections(conn, renewal["id"]) == []


def test_the_funnel_events_carry_the_detail_keys_of_the_prd() -> None:
    assert state.AUDIT_FOR["reminder_sent"] == ("reminder_sent", ("step", "template"))
    assert state.AUDIT_FOR["inbound"] == ("owner_replied", ("kind",))
    assert state.AUDIT_FOR["options_shown"] == ("quotes_shown", ("quote_set_id", "via"))
    assert state.AUDIT_FOR["choose"] == (
        "insurer_chosen", ("quote_id", "insurer_code", "current_insurer_code", "premium")
    )
    for action, _ in state.AUDIT_FOR.values():
        assert action is None or action in audit.ACTIONS or action == "choice_cleared"


def test_a_missing_detail_key_is_a_programming_error_and_changes_nothing(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    with pytest.raises(ValueError, match="premium"):
        state.transition(conn, renewal["id"], "choose", "owner", {"quote_id": "q-1-X", "insurer_code": "X", "current_insurer_code": "Y"})
    assert _state(conn, renewal["id"]) == "quotes_shown"
    assert audit.list(conn, renewal["id"]) == []


def test_closing_stores_the_reason(conn, make_renewal) -> None:
    renewal = make_renewal(state="reminded")
    state.transition(conn, renewal["id"], "close", "owner", {"reason": "not_my_car"})
    row = conn.execute("SELECT state, closed_reason FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()
    assert (row["state"], row["closed_reason"]) == ("closed", "not_my_car")


def test_an_unknown_renewal_is_a_lookup_error(conn) -> None:
    with pytest.raises(LookupError):
        state.transition(conn, 999, "inbound", "owner", {"kind": "text"})


# ------------------------------------------------------------------ who may cause what


@pytest.mark.parametrize("actor", ["assistant", "simulated_assistant", "operator", "system", "payment_provider"])
@pytest.mark.parametrize(
    "current, event",
    [("quotes_shown", "choose"), ("insurer_chosen", "confirm_pay"), ("insurer_chosen", "change")],
)
def test_only_the_owner_can_choose_confirm_or_change(conn, make_renewal, actor, current, event) -> None:
    renewal = make_renewal(state=current)
    with pytest.raises(IllegalTransition):
        state.transition(conn, renewal["id"], event, actor, DETAIL[event])
    assert _state(conn, renewal["id"]) == current
    assert _rejections(conn, renewal["id"])[-1]["detail"]["reason"] == f"{actor} may not cause it"


@pytest.mark.parametrize("actor", ["owner", "assistant", "simulated_assistant", "operator", "system"])
def test_only_the_payment_provider_can_mark_paid(conn, make_renewal, actor) -> None:
    renewal = make_renewal(state="payment_pending")
    _paid_payment(conn, renewal["id"])
    with pytest.raises(IllegalTransition):
        state.transition(conn, renewal["id"], "paid", actor)
    assert _state(conn, renewal["id"]) == "payment_pending"


def test_the_assistant_can_cause_exactly_one_event() -> None:
    for actor in ("assistant", "simulated_assistant"):
        assert [event for event, actors in state.ACTORS_FOR.items() if actor in actors] == ["options_shown"]


def test_paid_needs_a_payment_the_provider_confirmed(conn, make_renewal) -> None:
    renewal = make_renewal(state="payment_pending")
    with pytest.raises(IllegalTransition) as caught:
        state.transition(conn, renewal["id"], "paid", "payment_provider")
    assert "confirmed" in caught.value.reason
    assert _state(conn, renewal["id"]) == "payment_pending"

    _paid_payment(conn, renewal["id"])
    assert state.transition(conn, renewal["id"], "paid", "payment_provider") == "paid"


def test_issued_needs_a_policy(conn, make_renewal) -> None:
    renewal = make_renewal(state="paid")
    _paid_payment(conn, renewal["id"])
    with pytest.raises(IllegalTransition):
        state.transition(conn, renewal["id"], "issued", "system")
    assert _state(conn, renewal["id"]) == "paid"


def test_try_transition_gives_none_and_still_audits(conn, make_renewal) -> None:
    renewal = make_renewal(state="issued")
    assert state.try_transition(conn, renewal["id"], "close", "owner", {"reason": "sold"}) is None
    assert len(_rejections(conn, renewal["id"])) == 1
    assert state.can("issued", "close") is False and state.can("due", "close") is True


def test_a_rejection_inside_a_transaction_survives_when_the_caller_carries_on(conn, make_renewal) -> None:
    renewal = make_renewal(state="engaged")
    with db.transaction(conn):
        assert state.try_transition(conn, renewal["id"], "confirm_pay", "owner") is None
    assert len(_rejections(conn, renewal["id"])) == 1


# ------------------------------------------------------------------ the tap registry


def test_the_main_journey_taps_are_registered() -> None:
    import app.engine  # noqa: F401  (importing the package registers the handlers)

    for tap_id in (
        "see_options", "compare", "see_all", "confirm_pay", "change", "check_again", "talk_to_person",
        "something_wrong", "not_my_car", "sold", "renewed_elsewhere",
    ):
        assert registry.dispatch(tap_id) is not None, tap_id
    assert registry.dispatch("choose:q-1-SBI_GENERAL") is not None
    assert registry.dispatch("choose") is None  # the prefix needs its colon
    assert registry.dispatch("pay_now") is None and registry.dispatch("") is None and registry.dispatch(None) is None


def test_dispatch_prefers_an_exact_id_then_the_longest_prefix(monkeypatch) -> None:
    monkeypatch.setattr(registry, "_exact", {})
    monkeypatch.setattr(registry, "_prefix", {})

    @registry.on_tap("zz:")
    def short(conn, renewal_id, tap_id):
        return "short"

    @registry.on_tap("zz:deep:")
    def deep(conn, renewal_id, tap_id):
        return "deep"

    @registry.on_tap("zz:deep:exact")
    def exact(conn, renewal_id, tap_id):
        return "exact"

    assert registry.dispatch("zz:deep:exact") is exact
    assert registry.dispatch("zz:deep:other") is deep
    assert registry.dispatch("zz:other") is short
    assert registry.dispatch("yy:other") is None
    assert registry.registered_ids() == ["zz:", "zz:deep:", "zz:deep:exact"]
    assert registry.is_registered("zz:1") and not registry.is_registered("zz")

    @registry.on_tap("zz:")
    def newer(conn, renewal_id, tap_id):
        return "newer"

    assert registry.dispatch("zz:other") is newer  # registering again replaces the handler


def test_a_handler_needs_an_id() -> None:
    with pytest.raises(ValueError):
        registry.on_tap("")
