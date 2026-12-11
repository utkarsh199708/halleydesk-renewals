"""Shared test fixtures. Every test runs with no API key, no network and its own temporary database.

Always on (autouse):

* the settings are reset to their defaults and ``RENEWALS_DB_PATH`` points at a
  file under pytest's ``tmp_path`` (the saved signing secret lands beside it);
* the clock is fixed at ``FIXED_NOW`` (25 Nov 2026, 10:00 India time). Move it
  with ``app.clock.set_fixed`` or ``app.clock.advance``; it is reset after each test;
* the assistant outcome counts of ``app.ai.assistant_status()`` start empty.

On request:

* ``conn``            an open connection to the temporary database (tables created);
* ``app``, ``client`` the web app and a TestClient for it. The app starts with an empty
                      database: nothing is seeded or imported on start-up;
* ``renewal_record``  ``renewal_record(**overrides)`` gives a complete RenewalDue as a dict;
* ``make_renewal``    ``make_renewal(**overrides)`` inserts a renewal and returns its row as a dict.

Every TestClient addresses ``http://127.0.0.1`` (``LOCAL_BASE_URL``), not Starlette's ``http://testserver``: with no
access code the demo answers only this machine's Host (RR-336), and the product does not allow ``testserver``.
"""

from __future__ import annotations

import copy
import functools
import itertools
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app import clock, db
from app.models import RenewalDue

FIXED_NOW = datetime(2026, 11, 25, 10, 0, 0, tzinfo=clock.IST)
LOCAL_BASE_URL = "http://127.0.0.1"


def _address_this_machine() -> None:
    """Make ``LOCAL_BASE_URL`` the default base URL of every TestClient made in the tests (RR-336), so a test
    written with ``TestClient(app)`` sends ``Host: 127.0.0.1`` like a browser on this machine."""
    real_init = TestClient.__init__
    if getattr(real_init, "addresses_this_machine", False):
        return

    @functools.wraps(real_init)
    def init(self: TestClient, app: Any, base_url: str = LOCAL_BASE_URL, *args: Any, **kwargs: Any) -> None:
        real_init(self, app, base_url, *args, **kwargs)

    init.addresses_this_machine = True  # type: ignore[attr-defined]
    TestClient.__init__ = init  # type: ignore[method-assign]


_address_this_machine()

_RECORD_SECTIONS = ("renewal_id", "policy", "vehicle", "customer", "dealer", "kyc", "_demo")


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Default settings, no key, and a database file that belongs to this test alone."""
    for name in list(os.environ):
        if name.startswith(("RENEWALS_", "HD_SSO")) or name in ("ANTHROPIC_API_KEY", "PORT"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("RENEWALS_DB_PATH", str(tmp_path / "var" / "renewals.db"))


@pytest.fixture(autouse=True)
def fixed_now() -> Iterator[datetime]:
    """Hold the clock at FIXED_NOW for the test."""
    clock.set_fixed(FIXED_NOW)
    yield FIXED_NOW
    clock.reset()


@pytest.fixture(autouse=True)
def _fresh_assistant_status() -> Iterator[None]:
    """Start each test with no recorded assistant outcomes (the counts are process-wide)."""
    from app import ai

    ai.reset_status()
    yield
    ai.reset_status()


@pytest.fixture
def db_path(_isolated_settings: None) -> Path:
    """The path of this test's database file."""
    from app.config import get_settings

    return get_settings().db_path


@pytest.fixture
def conn(db_path: Path) -> Iterator[Any]:
    """An autocommit connection to the temporary database, with the tables created."""
    connection = db.connect()
    db.init_schema(connection)
    yield connection
    connection.close()


@pytest.fixture
def app(_isolated_settings: None) -> Any:
    """The web app, built with the test settings. Start-up neither seeds nor imports."""
    from app.main import create_app

    return create_app(seed_on_start=False)


@pytest.fixture
def client(app: Any) -> Iterator[TestClient]:
    """A TestClient that has run the app's start-up. Redirects are not followed."""
    with TestClient(app, base_url=LOCAL_BASE_URL, follow_redirects=False) as test_client:
        yield test_client


def _merge(base: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Lay ``changes`` over ``base``, going into nested dicts."""
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def _rohan_record() -> dict[str, Any]:
    """Rohan Mehta's renewal: Tata Nexon, DL3CAB1234, HDFC ERGO, no claim, bonus 25%.

    Written out here in full so tests do not depend on the files in app/data.
    The policy ends 30 days after the clock's today.
    """
    expiry = clock.today() + timedelta(days=30)
    return {
        "renewal_id": "V2-RNW-000001",
        "policy": {
            "policy_number": "DEMO-HDFC_ERGO-2025-100101",
            "insurer_code": "HDFC_ERGO",
            "cover_type": "comprehensive",
            "start_date": (expiry - timedelta(days=364)).isoformat(),
            "expiry_date": expiry.isoformat(),
            "idv": 875000,
            "ncb_percent": 25,
            "addons": ["zero_dep", "roadside_assistance"],
            "claims_in_term": 0,
            "last_claim_month": None,
            "financier": None,
        },
        "vehicle": {
            "registration_number": "DL3CAB1234",
            "make": "Tata",
            "model": "Nexon",
            "variant": "XZ+",
            "fuel": "Petrol",
            "cubic_capacity": 1199,
            "manufacture_year": 2022,
            "registration_date": "2023-01-10",
            "rto_code": "DL03",
            "ex_showroom_price": 1250000,
        },
        "customer": {
            "customer_id": "V2-CUS-000001",
            "full_name": "Rohan Mehta",
            "mobile_e164": "+910000000101",
            "email": "rohan.mehta@example.com",
            "preferred_language": "en",
            "whatsapp_opt_in": True,
            "opt_in_at": "2023-01-10T11:00:00+05:30",
            "opt_in_source": "dealer sale form (sample)",
        },
        "dealer": {
            "dealer_code": "DLR-014",
            "dealer_name": "Demo Motors Dwarka (sample dealer)",
            "city": "Delhi",
            "brand_tier": "passenger",
            "workshop_cashless_insurers": ["HDFC_ERGO", "BAJAJ_ALLIANZ", "ICICI_LOMBARD", "TATA_AIG", "ROYAL_SUNDARAM"],
        },
        "kyc": {"status": "on_record"},
        "_demo": {"expires_in_days": 30, "scenario": "hero_english"},
    }


@pytest.fixture
def renewal_record() -> Callable[..., dict[str, Any]]:
    """``renewal_record(policy={"claims_in_term": 1})``: Rohan's record with changes laid over it."""

    def build(**overrides: Any) -> dict[str, Any]:
        return _merge(_rohan_record(), copy.deepcopy(overrides))

    return build


@pytest.fixture
def make_renewal(conn: Any) -> Callable[..., dict[str, Any]]:
    """Insert a renewal and return its row as a dict.

    ``make_renewal()`` inserts Rohan Mehta's renewal in state ``due``. Keyword
    arguments change it:

    * a section of the record (``policy``, ``vehicle``, ``customer``, ``dealer``,
      ``kyc``, ``_demo``, ``renewal_id``) is laid over Rohan's record, for example
      ``make_renewal(policy={"claims_in_term": 1, "ncb_percent": 20})``;
    * ``record={...}`` does the same for several sections at once;
    * anything else is a column of the ``renewals`` table, for example
      ``make_renewal(state="reminded", reminders_sent=1)``.

    A second call in the same test gets the next ``renewal_id`` unless one is given.
    """
    counter = itertools.count(1)
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(renewals)")]

    def make(record: dict[str, Any] | None = None, **overrides: Any) -> dict[str, Any]:
        number = next(counter)
        changes = copy.deepcopy(record or {})
        for section in _RECORD_SECTIONS:
            if section in overrides:
                changes[section] = copy.deepcopy(overrides.pop(section))
        unknown = [name for name in overrides if name not in columns or name in ("id", "record")]
        if unknown:
            raise TypeError(f"make_renewal: not a record section or a renewals column: {', '.join(unknown)}")

        data = _rohan_record()
        if number > 1 and "renewal_id" not in changes:
            data["renewal_id"] = f"V2-RNW-{number:06d}"
        validated = RenewalDue.model_validate(_merge(data, changes))

        row: dict[str, Any] = {
            "v2_renewal_id": validated.renewal_id,
            "record": db.to_json(validated.to_record()),
            "state": "due",
            "expiry_date": validated.policy.expiry_date.isoformat(),
            "owner_name": validated.customer.full_name,
            "owner_first_name": validated.customer.first_name,
            "mobile": validated.customer.mobile_e164,
            "dealer_code": validated.dealer.dealer_code,
            "language": "en",
            "consent_opted_in": int(validated.customer.whatsapp_opt_in),
            "consent_at": None,
            "consent_source": None,
            "scenario": validated.demo.scenario if validated.demo else None,
        }
        if validated.customer.whatsapp_opt_in:
            row["consent_at"] = clock.iso(validated.customer.opt_in_at)
            row["consent_source"] = validated.customer.opt_in_source
        row.update(overrides)

        names = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        cursor = conn.execute(f"INSERT INTO renewals ({names}) VALUES ({marks})", list(row.values()))
        stored = conn.execute("SELECT * FROM renewals WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return dict(stored)

    return make
