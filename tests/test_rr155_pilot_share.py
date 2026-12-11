"""RR-155 (X-10): the pilot's hold-out share is 20% where a pilot is configured.

Decision 1 of the platform's metrics (accepted 6 December 2026): a 20% hold-out with one assignment
rule for both channels. ``RENEWALS_PILOT=on`` makes 20 the default share; the rule stays
``key-mod100.v1`` (the first 8 hex characters of the keyed policy hash, modulo 100). Every secret here
is a throwaway made up when the test starts.
"""

from __future__ import annotations

import secrets
from typing import Any

import pytest

from app import pilot
from app.config import ConfigError, check_startable
from app.hd_events import settings
from tests.test_x10_outcome_events import (  # noqa: F401 - fixtures are used by name
    Collector, _clean_slate, collector, events_on, hash_secret, import_records, keyed, stored_events,
)


def _book(renewal_record: Any, count: int = 60) -> tuple[list[str], list[dict[str, Any]]]:
    numbers = [f"DEMO-HDFC_ERGO-2025-{300000 + n:06d}" for n in range(count)]
    records = [renewal_record(renewal_id=f"V2-RNW-{7000 + n:06d}", policy={"policy_number": number})
               for n, number in enumerate(numbers)]
    return numbers, records


def test_the_pilot_share_is_20_percent_where_a_pilot_is_configured(
    conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RENEWALS_PILOT", "on")
    assert settings.pilot_configured() is True
    assert settings.holdout_percent() == settings.PILOT_HOLDOUT_PERCENT == 20

    numbers, records = _book(renewal_record)
    import_records(conn, records)
    events = stored_events(conn)
    assert len(events) == len(numbers)
    assert {e["data"]["assignment_rule_version"] for e in events} == {"key-mod100.v1:h20"}
    by_key = {e["data"]["policy_key"]: e["data"]["group"] for e in events}
    for number in numbers:  # the shared rule, worked out here without the product's code
        key = keyed(hash_secret, number)
        assert by_key[key] == ("holdout" if int(key[:8], 16) % 100 < 20 else "ria")
    assert set(by_key.values()) == {"ria", "holdout"}


def test_without_a_pilot_the_share_stays_0_and_switching_events_on_stops_no_reminder(
    conn: Any, events_on: Collector, renewal_record: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert settings.pilot_configured() is False
    assert settings.holdout_percent() == 0
    monkeypatch.setenv("RENEWALS_PILOT", "off")
    assert settings.holdout_percent() == 0
    _, records = _book(renewal_record, 20)
    import_records(conn, records)
    assert {e["data"]["group"] for e in stored_events(conn)} == {"ria"}
    assert {e["data"]["assignment_rule_version"] for e in stored_events(conn)} == {"key-mod100.v1:h0"}


def test_in_a_pilot_a_share_that_is_set_still_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_PILOT", "on")
    monkeypatch.setenv("RENEWALS_HOLDOUT_PERCENT", "10")
    assert settings.holdout_percent() == 10
    monkeypatch.setenv("RENEWALS_HOLDOUT_PERCENT", "0")  # no consent to a hold-out yet: none is kept
    assert settings.holdout_percent() == 0


def test_the_pilot_share_only_adds_policies_to_a_smaller_share(hash_secret: str) -> None:
    """The same rule at 20 holds out every policy it held out at 10, so the two channels agree as the share grows."""
    keys = [keyed(hash_secret, f"DEMO-HDFC_ERGO-2025-{400000 + n:06d}") for n in range(500)]
    at = {share: {key for key in keys if int(key[:8], 16) % 100 < share} for share in (10, 20)}
    assert at[10] < at[20]
    assert 0.12 < len(at[20]) / len(keys) < 0.28  # about one in five


def test_the_pilot_share_is_the_one_in_five_of_the_synthetic_pilot_report() -> None:
    assert settings.PILOT_HOLDOUT_PERCENT == round(pilot.HOLDOUT_SHARE * 100)


def test_a_wrong_pilot_setting_stops_the_start_up_and_names_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_PILOT", "yes please")
    check_startable()  # events off: the setting is not read, as every other setting of events
    monkeypatch.setenv("HD_EVENTS", "on")
    monkeypatch.setenv("HD_EVENTS_URL", "https://collector.halleydesk.example")
    monkeypatch.setenv("HD_EVENTS_KEY", secrets.token_hex(20))
    monkeypatch.setenv("HD_EVENTS_HASH_SECRET_DEMO_MOTORS", secrets.token_hex(20))
    with pytest.raises(ConfigError, match="RENEWALS_PILOT must be on or off"):
        check_startable()
    monkeypatch.setenv("RENEWALS_PILOT", "on")
    check_startable()


def test_with_events_off_a_pilot_places_nothing(
    conn: Any, renewal_record: Any, monkeypatch: pytest.MonkeyPatch, hash_secret: str
) -> None:
    monkeypatch.setenv("RENEWALS_PILOT", "on")
    monkeypatch.setenv("HD_EVENTS_HASH_SECRET_DEMO_MOTORS", hash_secret)
    _, records = _book(renewal_record, 10)
    import_records(conn, records)
    tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert not any(name.startswith("hd_") for name in tables)
