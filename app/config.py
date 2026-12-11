"""Settings, read from the environment (PRD section 11.7).

``get_settings()`` reads the environment on every call, so a test can change a
variable and see the change at once. Nothing here stores the Anthropic key:
the settings only know whether one is set.

RR-137: a call compares the variables the last read used, the tenant and the
NCB windows file with what they are now, and returns the same ``Settings``
when nothing changed; anything that changed is read again in full.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import re
import threading
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path

from app.tenancy import (
    DEFAULT_TENANT_ID,
    TenantConfig,
    UnknownTenant,
    deployment_tenant_id,
    pinned_tenant_id,
    tenant_config,
)

ROOT = Path(__file__).resolve().parent.parent
"""The project folder (the one that holds ``app/`` and ``web/``)."""

WEB_DIR = ROOT / "web"

DEFAULT_PARTNER_NAME = "Demo Motors Insurance Broking"
DEFAULT_MODEL = "claude-haiku-5-5"
JUDGE_MODEL = "claude-sonnet-5-5"
"""The eval judge (RR-89 / C-04), pinned by exact id: never the model under test. Changing it means a new judge baseline."""
JUDGE_EFFORT = "low"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 4300
DEFAULT_DB_PATH = "var/renewals.db"

PRICE_TABLE = {
    "version": "2026-10-01.1",
    "effective": "2026-10-01",
    "label": "Estimate from list prices",
    "default_model": DEFAULT_MODEL,
    # US dollars per million tokens.
    "llm_usd_per_million": {
        "claude-haiku-5-5": {"input": 0.10, "cache_read": 0.01, "cache_write": 0.125, "output": 0.50},
    },
    # Template rates (marketing, utility) are NOT here: they live in app/channel/templates.py (RR-94).
    # Only the service rate lives here, because templates.py prices service at 0.0 (inside the window).
    "service_inr": 0.115,
    "free_service_messages_per_month": 1000,
    # Used only to show one total in rupees; the dollar and rupee parts are always shown apart.
    "usd_inr_assumed": 88.0,
}
"""The versioned price table behind the console cost panel. List prices, not a bill. Change a price by adding a
new version with a new effective date."""

LLM_CHOICES = ("auto", "claude", "simulated")

_QUIET_HOURS = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")
_HOST_HEADER = re.compile(r"^[A-Za-z0-9.\-:\[\]]{1,255}$")

# The base address of the request being served, set by the HTTP middleware.
_request_base: ContextVar[str | None] = ContextVar("renewals_request_base", default=None)


class ConfigError(RuntimeError):
    """A setting is wrong, or the app must not start with these settings."""


def _non_negative_float(name: str, default: float, *, minimum: float = 0.0) -> float:
    """A float from the environment; the default when it is missing, not a number or below ``minimum``."""
    raw = (_getenv(name) or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value >= minimum and value == value and value != float("inf") else default


@dataclass(frozen=True)
class Settings:
    """One read of the environment. Field names follow the variable names."""

    has_api_key: bool
    llm: str
    llm_model: str
    llm_effort: str
    partner_name: str
    tenant_id: str
    brand_name: str
    dealer_group_name: str
    insurer_panel_path: Path
    dealers_path: Path
    vehicle_catalog_path: Path
    renewals_feed_path: Path
    bind_host: str
    port: int
    public_base_url: str | None
    db_path: Path
    secret: str | None = field(repr=False)
    access_code: str | None = field(repr=False)
    quiet_hours: str
    reminder_cap: int
    ncb_grace_days: int
    ncb_grace_days_car: int
    ncb_grace_days_two_wheeler: int
    quote_valid_hours: int
    show_service_facts: bool
    baseline_tat: str | None
    reminder_style: str = "utility"
    bsp_markup_inr: float = 0.0
    usd_inr: float = 88.0
    scheduler: bool = False
    scheduler_interval_seconds: int = 60
    send_retry_minutes: int = 5
    """RR-334: minutes from a transient refusal of a scheduled reminder to its first retry; each later wait doubles."""
    send_retry_max_tries: int = 4
    """RR-334: how many times in all a scheduled reminder is tried when the channel refuses it for a passing
    reason (the first try included); past this it is dropped with its last reason. 1 means no retry."""

    @property
    def var_dir(self) -> Path:
        """The folder for tenant-local runtime state and its saved signing secret."""
        if self.tenant_id == DEFAULT_TENANT_ID:
            return self.db_path.parent
        return self.db_path.parent / self.tenant_id

    @property
    def secret_path(self) -> Path:
        """Where the signing secret is saved when RENEWALS_SECRET is unset."""
        return self.var_dir / "secret"

    @property
    def assistant_mode(self) -> str:
        """``claude`` when a key is set and not switched off, else ``simulated``."""
        if self.llm != "simulated" and self.has_api_key:
            return "claude"
        return "simulated"

    @property
    def is_loopback(self) -> bool:
        """True when the app listens on this machine only."""
        return is_loopback(self.bind_host)

    @property
    def quiet_hours_window(self) -> tuple[time, time] | None:
        """The quiet hours as (start, end) in India time, or None when off."""
        match = _QUIET_HOURS.match(self.quiet_hours)
        if not match:
            return None
        h1, m1, h2, m2 = (int(part) for part in match.groups())
        return time(h1, m1), time(h2, m2)

    def in_quiet_hours(self, moment: datetime) -> bool:
        """Is this moment inside the quiet hours? Always False when they are off."""
        window = self.quiet_hours_window
        if window is None:
            return False
        start, end = window
        clock_time = moment.time().replace(tzinfo=None)
        if start <= end:
            return start <= clock_time < end
        return clock_time >= start or clock_time < end  # the window crosses midnight

    def quiet_hours_end(self, moment: datetime) -> datetime | None:
        """When the quiet hours that hold this moment end; None when the moment is outside them.

        Before midnight in a window that crosses it, that is the end time on the next day; after
        midnight, the end time on the same day.
        """
        window = self.quiet_hours_window
        if window is None or not self.in_quiet_hours(moment):
            return None
        _, end = window
        ends = moment.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
        if ends <= moment:
            ends += timedelta(days=1)
        return ends

    @property
    def base_url(self) -> str:
        """Base address for pay links and document links, with no trailing slash.

        RENEWALS_PUBLIC_BASE_URL when set; else the address of the request being
        served; else this machine and the configured port.
        """
        if self.public_base_url:
            return self.public_base_url
        from_request = _request_base.get()
        if from_request:
            return from_request
        host = self.bind_host if self.is_loopback else DEFAULT_HOST
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{self.port}"


def is_loopback(host: str) -> bool:
    """True for 127.0.0.1, localhost, ::1 and other loopback addresses."""
    host = (host or "").strip().lower().strip("[]")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _text(name: str) -> str | None:
    """An environment variable with spaces trimmed; None when unset or empty."""
    value = _getenv(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _int(name: str, default: int, minimum: int = 0) -> int:
    raw = _text(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, not {raw!r}.") from None
    if value < minimum:
        raise ConfigError(f"{name} must be {minimum} or more, not {value}.")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = _text(name)
    if raw is None:
        return default
    lowered = raw.lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"{name} must be true or false, not {raw!r}.")


def _tenant_secret(configured: str | None, tenant_id: str) -> str | None:
    """The signing secret for one tenant.

    The demo tenant uses ``RENEWALS_SECRET`` as it is. Every other tenant gets a key
    derived from it and its own id, so one configured secret never lets a link or a
    signed event made for one tenant verify in another. Unset stays unset: each
    tenant then generates and saves its own secret under its own runtime folder.
    """
    if configured is None or tenant_id == DEFAULT_TENANT_ID:
        return configured
    return hmac.new(configured.encode("utf-8"), b"renewals-tenant:" + tenant_id.encode("utf-8"), hashlib.sha256).hexdigest()


_SECRET_PRESENCE_ONLY = frozenset({"ANTHROPIC_API_KEY"})
"""Variables whose value the settings never hold: only whether one is set is compared (and remembered)."""
_NCB_WINDOWS_FILE = ROOT / "app" / "data" / "ncb_windows.json"
_reading: ContextVar[dict[str, object] | None] = ContextVar("renewals_settings_reading", default=None)
_settings_memo: dict[TenantConfig, tuple[tuple[tuple[str, object], ...], object, Settings]] = {}
_settings_lock = threading.Lock()


def _seen(name: str, value: str | None) -> object:
    """What a read of ``name`` is remembered as: the value, or for the key only whether it is set."""
    if name in _SECRET_PRESENCE_ONLY:
        return value is not None and bool(value.strip())
    return value


def _getenv(name: str) -> str | None:
    """``os.environ.get``, noted while the settings are being read (RR-137), so a later call can tell a change."""
    value = os.environ.get(name)
    reading = _reading.get()
    if reading is not None:
        reading.setdefault(name, _seen(name, value))
    return value


def _ncb_windows_stamp() -> object:
    try:
        stat = _NCB_WINDOWS_FILE.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def clear_settings_cache() -> None:
    """Forget the remembered settings, so the next call reads everything again (RR-137)."""
    with _settings_lock:
        _settings_memo.clear()


def get_settings() -> Settings:
    """The settings for the active tenant. Raises ConfigError on a bad value.

    RR-137: a turn asked for the settings hundreds of times, and each read resolved the tenant's
    data files and read the NCB windows file again. The last read for each tenant is remembered
    with every variable it used; it is returned while each of those variables, the pinned tenant,
    the tenant's registry entry and the NCB windows file are unchanged. Any change is read again
    in full, so a changed variable takes effect on the next call, as before.
    """
    try:
        tenant = tenant_config()
    except UnknownTenant as error:
        raise ConfigError("RENEWALS_TENANT_ID must name a configured tenant.") from error
    stamp = (pinned_tenant_id(), _ncb_windows_stamp())
    remembered = _settings_memo.get(tenant)
    if remembered is not None:
        used, was_stamp, settings = remembered
        if was_stamp == stamp and all(_seen(name, os.environ.get(name)) == value for name, value in used):
            return settings
    reading: dict[str, object] = {}
    token = _reading.set(reading)
    try:
        settings = _read_settings()
    finally:
        _reading.reset(token)
    with _settings_lock:
        if len(_settings_memo) > 64:  # a handful of tenants; never grows without bound
            _settings_memo.clear()
        _settings_memo[tenant] = (tuple(reading.items()), stamp, settings)
    return settings


def _read_settings() -> Settings:
    """Read the settings from the environment. Raises ConfigError on a bad value."""
    llm = (_text("RENEWALS_LLM") or "auto").lower()
    if llm not in LLM_CHOICES:
        raise ConfigError(f"RENEWALS_LLM must be auto, claude or simulated, not {llm!r}.")

    quiet = (_text("RENEWALS_QUIET_HOURS") or "off").lower()
    if quiet != "off" and not _QUIET_HOURS.match(quiet):
        raise ConfigError("RENEWALS_QUIET_HOURS must be off or a range such as 21:00-09:00.")

    # Cloud Run tells the container which port to use through PORT.
    port = _int("PORT", 0) or _int("RENEWALS_PORT", DEFAULT_PORT, minimum=1)
    if not 1 <= port <= 65535:
        raise ConfigError(f"The port must be between 1 and 65535, not {port}.")

    try:
        tenant = tenant_config()
    except UnknownTenant as error:
        raise ConfigError("RENEWALS_TENANT_ID must name a configured tenant.") from error

    custom_db_path = _text("RENEWALS_DB_PATH")
    db_text = custom_db_path or DEFAULT_DB_PATH
    if ":memory:" in db_text or "mode=memory" in db_text:
        raise ConfigError("RENEWALS_DB_PATH must be a file. An in-memory database is not supported.")
    db_path = Path(db_text)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    if tenant.tenant_id != DEFAULT_TENANT_ID:
        if custom_db_path:
            db_path = db_path.with_name(f"{db_path.stem}.{tenant.tenant_id}{db_path.suffix}")
        else:
            db_path = ROOT / "var" / "tenants" / f"{tenant.tenant_id}.db"

    style = (_text("RENEWALS_REMINDER_STYLE") or "utility").lower()
    if style not in ("utility", "marketing"):
        raise ConfigError(f"RENEWALS_REMINDER_STYLE must be utility or marketing, not {style!r}.")

    public = _text("RENEWALS_PUBLIC_BASE_URL")

    # RR-169: car / two-wheeler NCB windows. File defaults, then per-class env, then the
    # legacy RENEWALS_NCB_GRACE_DAYS for cars only. Numbers are unconfirmed against IRDAI.
    # Read the JSON here (not via app.quotes.ncb_rescue) so settings stay free of that import cycle.
    windows = {"car": 90, "two_wheeler": 120}
    try:
        import json as _json

        raw = _json.loads(_NCB_WINDOWS_FILE.read_text(encoding="utf-8")).get("windows") or {}
        for key in windows:
            try:
                windows[key] = max(0, int(raw.get(key, windows[key])))
            except (TypeError, ValueError):
                pass
    except (OSError, ValueError, TypeError):
        pass
    car_grace = _int("RENEWALS_NCB_GRACE_DAYS_CAR", windows["car"])
    if _text("RENEWALS_NCB_GRACE_DAYS") is not None:
        car_grace = _int("RENEWALS_NCB_GRACE_DAYS", car_grace)
    two_wheeler_grace = _int("RENEWALS_NCB_GRACE_DAYS_TWO_WHEELER", windows["two_wheeler"])

    return Settings(
        has_api_key=_text("ANTHROPIC_API_KEY") is not None,
        llm=llm,
        llm_model=_text("RENEWALS_LLM_MODEL") or DEFAULT_MODEL,
        llm_effort=(_text("RENEWALS_LLM_EFFORT") or "low").lower(),
        # The override names the deployment's own tenant (the pinned one, else demo), never the others.
        partner_name=(
            (_text("RENEWALS_PARTNER_NAME") if tenant.tenant_id == deployment_tenant_id() else None)
            or tenant.broker_name
            or DEFAULT_PARTNER_NAME
        ),
        tenant_id=tenant.tenant_id,
        brand_name=tenant.brand_name,
        dealer_group_name=tenant.dealer_group_name,
        insurer_panel_path=tenant.insurer_panel_path,
        dealers_path=tenant.dealers_path,
        vehicle_catalog_path=tenant.vehicle_catalog_path,
        renewals_feed_path=tenant.renewals_feed_path,
        bind_host=_text("RENEWALS_BIND_HOST") or DEFAULT_HOST,
        port=port,
        public_base_url=public.rstrip("/") if public else None,
        db_path=db_path,
        secret=_tenant_secret(_text("RENEWALS_SECRET"), tenant.tenant_id),
        access_code=_text("RENEWALS_ACCESS_CODE"),
        quiet_hours=quiet,
        reminder_cap=_int("RENEWALS_REMINDER_CAP", 5),
        ncb_grace_days=car_grace,  # backward compatible alias of the car window
        ncb_grace_days_car=car_grace,
        ncb_grace_days_two_wheeler=two_wheeler_grace,
        quote_valid_hours=_int("RENEWALS_QUOTE_VALID_HOURS", 168, minimum=1),
        show_service_facts=_bool("RENEWALS_SHOW_SERVICE_FACTS", True),
        baseline_tat=_text("RENEWALS_BASELINE_TAT"),
        reminder_style=style,
        bsp_markup_inr=_non_negative_float("RENEWALS_BSP_MARKUP_INR", 0.0),
        usd_inr=_non_negative_float("RENEWALS_USD_INR", 88.0, minimum=1.0),
        # Off unless switched on, so the demo never sends a message nobody pressed a button for (RR-16).
        scheduler=_bool("RENEWALS_SCHEDULER", False),
        scheduler_interval_seconds=_int("RENEWALS_SCHEDULER_INTERVAL_SECONDS", 60, minimum=1),
        send_retry_minutes=_int("RENEWALS_SEND_RETRY_MINUTES", 5, minimum=1),
        send_retry_max_tries=_int("RENEWALS_SEND_RETRY_MAX_TRIES", 4, minimum=1),
    )


def check_startable(settings: Settings | None = None) -> Settings:
    """Refuse to start when the app is open to other machines with no access code.

    Returns the settings when it is safe to start; raises ConfigError otherwise.
    """
    settings = settings or get_settings()
    if not settings.is_loopback and not settings.access_code:
        raise ConfigError(
            f"Refusing to start: RENEWALS_BIND_HOST is {settings.bind_host}, which other machines "
            "can reach, and RENEWALS_ACCESS_CODE is not set. Set an access code, or bind to 127.0.0.1."
        )
    source = (_text("RENEWALS_PRICE_SOURCE") or "demo").lower()  # RR-20: v2.0 prices are not wired into the engine yet
    if source != "demo":
        raise ConfigError(
            f"Refusing to start: RENEWALS_PRICE_SOURCE is {source!r}. Only 'demo' runs in this build: the v2.0 clients "
            "exist (app/v2) but the engine is not wired to them yet (docs/v2-adapter-contract.md, section 10). Unset it."
        )
    from app.hd_events.settings import check_settings as check_outcome_events  # X-10: nothing to check while off

    check_outcome_events()
    return settings


def set_request_base(scheme: str | None, host: str | None) -> None:
    """Remember the address of the request being served (called by the middleware)."""
    if scheme in ("http", "https") and host and _HOST_HEADER.match(host):
        _request_base.set(f"{scheme}://{host}")
    else:
        _request_base.set(None)
