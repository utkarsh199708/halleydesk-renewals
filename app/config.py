"""Settings, read from the environment (PRD section 11.7).

``get_settings()`` reads the environment on every call, so a test can change a
variable and see the change at once. Nothing here stores the Anthropic key:
the settings only know whether one is set.
"""

from __future__ import annotations

import ipaddress
import os
import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
"""The project folder (the one that holds ``app/`` and ``web/``)."""

WEB_DIR = ROOT / "web"

DEFAULT_PARTNER_NAME = "Demo Motors Insurance Broking"
DEFAULT_MODEL = "claude-haiku-5-5"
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
    raw = os.environ.get(name, "").strip()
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
    bind_host: str
    port: int
    public_base_url: str | None
    db_path: Path
    secret: str | None = field(repr=False)
    access_code: str | None = field(repr=False)
    quiet_hours: str
    reminder_cap: int
    ncb_grace_days: int
    quote_valid_hours: int
    show_service_facts: bool
    baseline_tat: str | None
    reminder_style: str = "utility"
    bsp_markup_inr: float = 0.0
    usd_inr: float = 88.0
    whatsapp_mode: str = "simulated"
    whatsapp_phone_number_id: str | None = None
    whatsapp_access_token: str | None = field(default=None, repr=False)
    whatsapp_app_secret: str | None = field(default=None, repr=False)
    whatsapp_verify_token: str | None = field(default=None, repr=False)
    whatsapp_graph_api_version: str = "v23.0"
    whatsapp_api_base_url: str = "https://graph.facebook.com"
    whatsapp_template_url_prefix: str | None = None

    @property
    def var_dir(self) -> Path:
        """The folder that holds the database and the saved secret."""
        return self.db_path.parent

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
    value = os.environ.get(name)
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


def get_settings() -> Settings:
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

    db_text = _text("RENEWALS_DB_PATH") or DEFAULT_DB_PATH
    if ":memory:" in db_text or "mode=memory" in db_text:
        raise ConfigError("RENEWALS_DB_PATH must be a file. An in-memory database is not supported.")
    db_path = Path(db_text)
    if not db_path.is_absolute():
        db_path = ROOT / db_path

    style = (_text("RENEWALS_REMINDER_STYLE") or "utility").lower()
    if style not in ("utility", "marketing"):
        raise ConfigError(f"RENEWALS_REMINDER_STYLE must be utility or marketing, not {style!r}.")

    public = _text("RENEWALS_PUBLIC_BASE_URL")

    whatsapp_mode = (_text("RENEWALS_WHATSAPP_MODE") or "simulated").lower()
    if whatsapp_mode not in ("simulated", "cloud"):
        raise ConfigError("RENEWALS_WHATSAPP_MODE must be simulated or cloud.")
    graph_version = (_text("RENEWALS_WHATSAPP_GRAPH_API_VERSION") or "v23.0").strip("/")
    if not re.fullmatch(r"v[0-9]+\.0", graph_version):
        raise ConfigError("RENEWALS_WHATSAPP_GRAPH_API_VERSION must look like v23.0.")
    api_base = (_text("RENEWALS_WHATSAPP_API_BASE_URL") or "https://graph.facebook.com").rstrip("/")
    template_url_prefix = _text("RENEWALS_WHATSAPP_TEMPLATE_URL_PREFIX")
    phone_number_id = _text("RENEWALS_WHATSAPP_PHONE_NUMBER_ID")
    whatsapp_access_token = _text("RENEWALS_WHATSAPP_ACCESS_TOKEN")
    whatsapp_app_secret = _text("RENEWALS_WHATSAPP_APP_SECRET")
    whatsapp_verify_token = _text("RENEWALS_WHATSAPP_VERIFY_TOKEN")
    if whatsapp_mode == "cloud" and not all(
        (phone_number_id, whatsapp_access_token, whatsapp_app_secret, whatsapp_verify_token)
    ):
        raise ConfigError(
            "Cloud WhatsApp mode needs RENEWALS_WHATSAPP_PHONE_NUMBER_ID, "
            "RENEWALS_WHATSAPP_ACCESS_TOKEN, RENEWALS_WHATSAPP_APP_SECRET and "
            "RENEWALS_WHATSAPP_VERIFY_TOKEN."
        )

    return Settings(
        has_api_key=_text("ANTHROPIC_API_KEY") is not None,
        llm=llm,
        llm_model=_text("RENEWALS_LLM_MODEL") or DEFAULT_MODEL,
        llm_effort=(_text("RENEWALS_LLM_EFFORT") or "low").lower(),
        partner_name=_text("RENEWALS_PARTNER_NAME") or DEFAULT_PARTNER_NAME,
        bind_host=_text("RENEWALS_BIND_HOST") or DEFAULT_HOST,
        port=port,
        public_base_url=public.rstrip("/") if public else None,
        db_path=db_path,
        secret=_text("RENEWALS_SECRET"),
        access_code=_text("RENEWALS_ACCESS_CODE"),
        quiet_hours=quiet,
        reminder_cap=_int("RENEWALS_REMINDER_CAP", 5),
        ncb_grace_days=_int("RENEWALS_NCB_GRACE_DAYS", 90),
        quote_valid_hours=_int("RENEWALS_QUOTE_VALID_HOURS", 168, minimum=1),
        show_service_facts=_bool("RENEWALS_SHOW_SERVICE_FACTS", True),
        baseline_tat=_text("RENEWALS_BASELINE_TAT"),
        reminder_style=style,
        bsp_markup_inr=_non_negative_float("RENEWALS_BSP_MARKUP_INR", 0.0),
        usd_inr=_non_negative_float("RENEWALS_USD_INR", 88.0, minimum=1.0),
        whatsapp_mode=whatsapp_mode,
        whatsapp_phone_number_id=phone_number_id,
        whatsapp_access_token=whatsapp_access_token,
        whatsapp_app_secret=whatsapp_app_secret,
        whatsapp_verify_token=whatsapp_verify_token,
        whatsapp_graph_api_version=graph_version,
        whatsapp_api_base_url=api_base,
        whatsapp_template_url_prefix=template_url_prefix,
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
    return settings


def set_request_base(scheme: str | None, host: str | None) -> None:
    """Remember the address of the request being served (called by the middleware)."""
    if scheme in ("http", "https") and host and _HOST_HEADER.match(host):
        _request_base.set(f"{scheme}://{host}")
    else:
        _request_base.set(None)
