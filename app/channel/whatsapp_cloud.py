"""The WhatsApp channel through Meta's Cloud API, called directly (RR-18, ADR docs/adr/whatsapp-route.md).

``WhatsAppCloudChannel`` implements the same ``Channel.send`` the engine already uses. It is chosen only
when ``RENEWALS_CHANNEL=whatsapp_cloud``; with that variable unset the demo keeps the simulator.

What it keeps to:

* **Settings by variable name, at call time.** The token, phone-number id, app secret and the rest are
  read from the environment when a call needs them, never at import, and never logged or stored. A
  missing setting refuses the send and names the variable, never a value.
* **The 24-hour window**, as the simulator models it (``renewals.window_expires_at``), and also 24 hours
  from the owner's last message as Meta timed it, whichever closes first. Outside it only an approved
  template goes; inside it, free-form session messages.
* **Templates exactly as approved.** A template message is sent only when its text matches the
  approved wording in ``TEMPLATE_SPECS`` word for word; the variable parts become the parameters. So
  the owner gets exactly what the console shows, and a demo-only line never reaches a real owner.
* **Opt-out.** An opted-out owner gets nothing except the exceptions of PRD 4.8, and a number Meta
  reports as having stopped messages gets nothing at all.
* **No blind retry.** A refusal from the service (4xx) stores nothing and raises ``ChannelRefused``.
  The channel never sends again by itself; the scheduler tries a reminder again later only when the
  refusal is transient (not reached, rate limit: ``app.channel.refusals``, RR-334).
  A send whose outcome is unknown (timeout after the request went, a 5xx, a dropped connection) is
  kept with status ``unknown`` and never sent again; a later status webhook settles it through
  ``biz_opaque_callback_data``.
* **Webhooks.** ``process_webhook`` checks ``X-Hub-Signature-256`` over the raw body with a constant-time
  compare before reading anything, ignores a message id it has seen, maps owner messages to
  ``InboundMessage``, and records delivery status, ``pricing.category`` and ``billable``, template
  status and quality, and the number's quality rating.

Its own records live in ``wa_cloud_*`` tables, created on first use beside the product tables. Every
field name of the service is written from its documentation as remembered and is an open item in
docs/whatsapp-go-live.md (section 12). Tests run against ``app.channel.mock_cloud_server`` only.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

import httpx

from app import clock
from app.channel import CHANNEL_ENV
from app.channel.limits import validate
from app.channel.simulator import WINDOW_CLOSED_REASON, _window_open
from app.channel.templates import TEMPLATE_META
from app.db import to_json, transaction
from app.interfaces import ChannelLimitError, ChannelRefused
from app.models import MAX_OWNER_TEXT, QUALIFIED_ROLES, InboundMessage, OutboundMessage

__all__ = [
    "CHANNEL_ENV",
    "CloudNotConfigured",
    "CloudTemplate",
    "WebhookRejected",
    "WebhookResult",
    "WhatsAppCloudChannel",
    "build_session_payload",
    "build_template_payload",
    "build_template_submission",
    "delivery_record",
    "is_suppressed",
    "match_template",
    "process_webhook",
    "quality_status",
    "submit_template",
    "verify_signature",
    "verify_subscription",
    "window_open",
]

log = logging.getLogger("renewals.channel.cloud")

# The names of the variables, never their values.
TOKEN_ENV = "RENEWALS_WA_ACCESS_TOKEN"
APP_SECRET_ENV = "RENEWALS_WA_APP_SECRET"
VERIFY_TOKEN_ENV = "RENEWALS_WA_VERIFY_TOKEN"
PHONE_NUMBER_ID_ENV = "RENEWALS_WA_PHONE_NUMBER_ID"
BUSINESS_ACCOUNT_ID_ENV = "RENEWALS_WA_BUSINESS_ACCOUNT_ID"
API_BASE_ENV = "RENEWALS_WA_API_BASE"
API_VERSION_ENV = "RENEWALS_WA_API_VERSION"
TIMEOUT_ENV = "RENEWALS_WA_TIMEOUT_SECONDS"
LANGUAGE_ENV = "RENEWALS_WA_TEMPLATE_LANGUAGE"

DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_LANGUAGE = "en"
WINDOW_HOURS = 24
SIGNATURE_HEADER = "x-hub-signature-256"
SIGNATURE_PREFIX = "sha256="
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

OPTED_OUT_REASON = "The owner has opted out, so no message is sent."
SUPPRESSED_REASON = "The Cloud API reported that this number has opted out of messages, so no message is sent."
NOT_REACHED_REASON = "The channel could not reach the Cloud API, so the message was not sent."
RATE_LIMIT_REASON = "The Cloud API rate limit was reached, so the message was not sent this time."
SYNTHETIC_REASON = "The owner's number is a synthetic demo number, so it is sent only to the local mock, never to the real service."
SYNTHETIC_NUMBER = re.compile(r"910\d{9}")
MISMATCH_REASON = "The message does not match the approved template wording for {name}, so it is not sent."

# Error codes of the service (to confirm against the current documentation, see the go-live note).
WINDOW_ERROR_CODES = frozenset({131047})
OPT_OUT_ERROR_CODES = frozenset({131050})
RATE_LIMIT_ERROR_CODES = frozenset({4, 80007, 130429, 131048, 131056})
TOKEN_ERROR_CODES = frozenset({190})

BLOCKED_TEMPLATE_STATUSES = frozenset({"PENDING", "REJECTED", "PAUSED", "DISABLED", "PENDING_DELETION", "DELETED"})
STATUS_RANK = {"sending": 0, "unknown": 0, "sent": 1, "delivered": 2, "read": 3}
PAYMENT_TEMPLATES = ("payment_received", "policy_issued", "payment_received_policy_issued", "payment_received_no_policy", "payment_received_hold_ended")
"""The same list as ``app.engine.send.PAYMENT_TEMPLATES`` (kept here, not imported: the engine imports the channel)."""


class CloudNotConfigured(ChannelRefused):
    """A setting the Cloud API channel needs is missing or unsafe. The reason names variables, never values."""


class WebhookRejected(Exception):
    """A webhook delivery that does not verify or cannot be read. Nothing was stored."""


# --------------------------------------------------------------------------
# Settings, read at call time
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class CloudConfig:
    """One read of the Cloud API settings. The token is left out of ``repr``."""

    api_base: str
    api_version: str
    phone_number_id: str
    business_account_id: str | None
    timeout: float
    language: str
    token: str = field(repr=False)


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def _is_loopback(url: str) -> bool:
    return (urlsplit(url).hostname or "") in LOOPBACK_HOSTS


def load_config(*, need_business_account: bool = False) -> CloudConfig:
    """Read the settings now. Raises CloudNotConfigured naming every missing variable."""
    needed = [TOKEN_ENV, PHONE_NUMBER_ID_ENV, API_BASE_ENV, API_VERSION_ENV]
    if need_business_account:
        needed.append(BUSINESS_ACCOUNT_ID_ENV)
    missing = [name for name in needed if _env(name) is None]
    if missing:
        raise CloudNotConfigured(f"The Cloud API channel is not configured: set {', '.join(missing)}.")
    base = str(_env(API_BASE_ENV)).rstrip("/")
    scheme = urlsplit(base).scheme
    if not (scheme == "https" or (scheme == "http" and _is_loopback(base))):
        raise CloudNotConfigured(f"{API_BASE_ENV} must be an https address (plain http only on this machine).")
    try:
        timeout = float(_env(TIMEOUT_ENV) or DEFAULT_TIMEOUT_SECONDS)
    except ValueError:
        timeout = DEFAULT_TIMEOUT_SECONDS
    if not 0 < timeout <= 60:
        timeout = DEFAULT_TIMEOUT_SECONDS
    return CloudConfig(
        api_base=base,
        api_version=str(_env(API_VERSION_ENV)).strip("/"),
        phone_number_id=str(_env(PHONE_NUMBER_ID_ENV)),
        business_account_id=_env(BUSINESS_ACCOUNT_ID_ENV),
        timeout=timeout,
        language=_env(LANGUAGE_ENV) or DEFAULT_LANGUAGE,
        token=str(_env(TOKEN_ENV)),
    )


# --------------------------------------------------------------------------
# The adapter's own tables
# --------------------------------------------------------------------------

# Every row that points at a message or a renewal goes with it (ON DELETE CASCADE): the demo reset empties
# ``db.TABLES``, which does not list these, and ids are reused afterwards. The stop list, template state and
# number quality belong to the business number, not to a renewal, and stay.
_TABLES = (
    """CREATE TABLE IF NOT EXISTS wa_cloud_outbound (
        message_id       INTEGER PRIMARY KEY REFERENCES messages (id) ON DELETE CASCADE,
        renewal_id       INTEGER NOT NULL REFERENCES renewals (id) ON DELETE CASCADE,
        to_number        TEXT    NOT NULL,
        wamid            TEXT    UNIQUE,
        status           TEXT    NOT NULL,
        status_at        TEXT,
        pricing_category TEXT,
        pricing_model    TEXT,
        pricing_type     TEXT,
        billable         INTEGER,
        error_code       INTEGER,
        error_title      TEXT,
        sent_at          TEXT    NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS wa_cloud_status_events (
        message_id INTEGER NOT NULL REFERENCES wa_cloud_outbound (message_id) ON DELETE CASCADE,
        status     TEXT    NOT NULL,
        meta_at    TEXT,
        PRIMARY KEY (message_id, status)
    )""",
    """CREATE TABLE IF NOT EXISTS wa_cloud_inbound (
        wamid       TEXT    PRIMARY KEY,
        renewal_id  INTEGER NOT NULL REFERENCES renewals (id) ON DELETE CASCADE,
        kind        TEXT    NOT NULL,
        meta_at     TEXT,
        received_at TEXT    NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_wa_cloud_inbound_renewal ON wa_cloud_inbound (renewal_id, meta_at)",
    """CREATE TABLE IF NOT EXISTS wa_cloud_suppressed (
        number     TEXT    PRIMARY KEY,
        error_code INTEGER,
        at         TEXT    NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS wa_cloud_templates (
        name       TEXT NOT NULL,
        language   TEXT NOT NULL,
        status     TEXT,
        quality    TEXT,
        reason     TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (name, language)
    )""",
    """CREATE TABLE IF NOT EXISTS wa_cloud_number_quality (
        display_phone_number TEXT PRIMARY KEY,
        event                TEXT,
        current_limit        TEXT,
        updated_at           TEXT NOT NULL
    )""",
)


def ensure_tables(conn: sqlite3.Connection) -> None:
    """Create the ``wa_cloud_*`` tables when missing. Safe inside an open transaction; never commits."""
    for statement in _TABLES:
        conn.execute(statement)


# --------------------------------------------------------------------------
# Numbers, the window and opt-out
# --------------------------------------------------------------------------


def to_wa_number(mobile: str | None) -> str:
    """The owner's mobile as the Cloud API wants it: digits only, country code first."""
    text = "".join(str(mobile or "").split())
    digits = re.sub(r"\D", "", text)
    if not text.startswith("+") or not 8 <= len(digits) <= 15:
        raise ChannelRefused("The owner's mobile number is not in international form, so no message is sent.")
    return digits


def is_synthetic_number(number: str) -> bool:
    """A demo number: country code 91 followed by a 0, which no real Indian mobile has (+9100000001NN is the
    seed range). These go only to the local mock, never to the real service."""
    return SYNTHETIC_NUMBER.fullmatch(number) is not None


def _renewal(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if row is None:
        raise LookupError(f"There is no renewal {renewal_id}.")
    return dict(row)


def window_open(conn: sqlite3.Connection, renewal: Mapping[str, Any]) -> bool:
    """The simulator's window (``window_expires_at``), closed sooner if Meta timed the owner's last message earlier."""
    if not _window_open(renewal["window_expires_at"]):
        return False
    ensure_tables(conn)
    row = conn.execute("SELECT MAX(meta_at) AS last FROM wa_cloud_inbound WHERE renewal_id = ?", (renewal["id"],)).fetchone()
    last = clock.parse(row["last"]) if row is not None else None
    return last is None or last + timedelta(hours=WINDOW_HOURS) > clock.now()


def is_suppressed(conn: sqlite3.Connection, number: str) -> bool:
    """True when the Cloud API reported that this number stopped receiving messages."""
    ensure_tables(conn)
    return conn.execute("SELECT 1 FROM wa_cloud_suppressed WHERE number = ?", (number,)).fetchone() is not None


def _allowed_after_opt_out(conn: sqlite3.Connection, renewal: Mapping[str, Any], message: OutboundMessage) -> bool:
    """The PRD 4.8 exceptions, checked again here: the engine also checks how many and when."""
    if message.category == "template" and message.meta.template_name in PAYMENT_TEMPLATES:
        paid = conn.execute("SELECT 1 FROM payments WHERE renewal_id = ? AND status = 'paid'", (renewal["id"],)).fetchone()
        return paid is not None
    if message.category != "session" or message.kind != "text":
        return False
    from app.engine import cards  # imported here: the engine imports the channel

    fixed = {
        builder(renewal, lang).text
        for builder in (cards.opt_out_confirmation, cards.messages_stopped)
        for lang in cards.languages()
    }
    return message.text in fixed


def _check_opt_out(conn: sqlite3.Connection, renewal: Mapping[str, Any], number: str, message: OutboundMessage) -> None:
    if is_suppressed(conn, number):
        raise ChannelRefused(SUPPRESSED_REASON)
    if renewal["opted_out_at"] and not _allowed_after_opt_out(conn, renewal, message):
        raise ChannelRefused(OPTED_OUT_REASON)


# --------------------------------------------------------------------------
# Session messages
# --------------------------------------------------------------------------

_SESSION_FIELDS = {
    "text": {"text"},
    "buttons": {"text", "buttons"},
    "list": {"text", "list_button", "rows"},
    "link_button": {"text", "link_title", "link_url"},
    "document": {"text", "document_name", "document_url"},
}
MAX_LIST_BUTTON = 20  # to confirm


def _envelope(to: str, kind: str, content: dict[str, Any]) -> dict[str, Any]:
    return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": kind, kind: content}


def build_session_payload(to: str, message: OutboundMessage) -> dict[str, Any]:
    """The Cloud API body for a free-form message. Raises ChannelRefused for anything it cannot carry whole."""
    allowed = _SESSION_FIELDS.get(message.kind)
    if allowed is None:
        raise ChannelRefused(f"A {message.kind} message cannot be sent as a session message.")
    extra = sorted(set(message.body()) - allowed)
    if extra:
        raise ChannelRefused(f"A {message.kind} message cannot also carry {', '.join(extra)}; nothing is cut off.")
    if message.kind != "document" and not message.text:
        raise ChannelRefused("A message needs text.")

    if message.kind == "text":
        return _envelope(to, "text", {"body": message.text, "preview_url": False})
    if message.kind == "buttons":
        if not message.buttons:
            raise ChannelRefused("A buttons message needs at least one button.")
        buttons = [{"type": "reply", "reply": {"id": b.id, "title": b.title}} for b in message.buttons]
        return _envelope(to, "interactive", {"type": "button", "body": {"text": message.text}, "action": {"buttons": buttons}})
    if message.kind == "list":
        if not message.list_button or not message.rows:
            raise ChannelRefused("A list message needs the label of its list button and at least one row.")
        if len(message.list_button) > MAX_LIST_BUTTON:
            raise ChannelLimitError(f"A list button label can be at most {MAX_LIST_BUTTON} characters.")
        rows = [
            {"id": r.id, "title": r.title, **({"description": r.description} if r.description else {})}
            for r in message.rows
        ]
        action = {"button": message.list_button, "sections": [{"title": message.list_button, "rows": rows}]}
        return _envelope(to, "interactive", {"type": "list", "body": {"text": message.text}, "action": action})
    if message.kind == "link_button":
        if not message.link_url or not message.link_title:
            raise ChannelRefused("A link button needs a title and an address.")
        action = {"name": "cta_url", "parameters": {"display_text": message.link_title, "url": message.link_url}}
        return _envelope(to, "interactive", {"type": "cta_url", "body": {"text": message.text}, "action": action})
    # document
    if not message.document_url:
        raise ChannelRefused("A document message needs the document's address.")
    document = {"link": message.document_url, "filename": message.document_name or "document.pdf"}
    if message.text:
        document["caption"] = message.text
    return _envelope(to, "document", document)


# --------------------------------------------------------------------------
# Templates: the approved wording, matched word for word
# --------------------------------------------------------------------------

_ANY = r"[^\n]+?"


@dataclass(frozen=True)
class CloudTemplate:
    """One template as submitted to Meta. ``body`` holds ``{{1}}``, ``{{2}}``... for the variable parts.

    ``params`` gives a label and a synthetic example for each part, in order; ``patterns`` narrows a
    part where two sit side by side. ``quick_replies`` are (our button id, title); ``url_button`` is
    the title of a link button whose address is the public base address, ``/pay/`` and the token.
    """

    name: str
    source: str
    body: str
    params: tuple[tuple[str, str], ...] = ()
    patterns: Mapping[int, str] = field(default_factory=dict)
    quick_replies: tuple[tuple[str, str], ...] = ()
    url_button: str | None = None
    document_header: bool = False

    def regex(self) -> re.Pattern[str]:
        pieces = re.split(r"\{\{(\d+)\}\}", self.body)
        out = []
        for index, piece in enumerate(pieces):
            out.append(f"({self.patterns.get(int(piece), _ANY)})" if index % 2 else re.escape(piece))
        return re.compile("".join(out))

    def fill(self, values: Sequence[str]) -> str:
        return re.sub(r"\{\{(\d+)\}\}", lambda m: values[int(m.group(1)) - 1], self.body)


_HELLO = "Hi {{1}}, this is Ria, the automated renewal assistant of {{2}}."
_HELLO_AGAIN = "Hi {{1}}, this is Ria again, the automated renewal assistant of {{2}}."
_STOP = "Reply STOP at any time to stop these messages."
_REMINDER_BUTTONS = (("see_options", "View policy details"), ("remind_later", "Remind me later"), ("not_my_car", "Not my car"))
_ENDS = {4: r"ends [^\n]+"}
_P_NAME = ("owner first name", "Rohan")
_P_PARTNER = ("partner name", "Demo Motors Insurance Broking")
_P_VEHICLE = ("vehicle with masked registration", "Sample Car (DL3C••1234)")
_P_ENDS = ("when the policy ends", "ends on 25 Dec 2026, in 30 days")
_P_DATE = ("policy end date", "25 Dec 2026")
_P_DEALER = ("dealer name", "Demo Motors Dwarka (sample dealer)")
_P_GRACE = ("No Claim Bonus grace period", "90 days")
_ISSUED = "Your policy is issued. {{1}}, policy number {{2}}, valid {{3}} to {{4}}."
_ISSUED_PARAMS = (("insurer name", "Sample Insurer"), ("policy number", "DEMO-SAMPLE-2026-000000"),
                  ("start date", "26 Dec 2026"), ("end date", "25 Dec 2027"), _P_DEALER)
_ISSUED_TAIL = "\nRenewed through {{5}}. Reply here any time if you need help."
_RECEIPT = "Payment of {{1}} received. Reference {{2}}."
_RECEIPT_PARAMS = (("amount", "₹12,345"), ("provider reference", "DEMO-PAY-000000"))
_ISSUED_AFTER_RECEIPT = "Your policy is issued. {{3}}, policy number {{4}}, valid {{5}} to {{6}}."
_ISSUED_TAIL_AFTER_RECEIPT = "\nRenewed through {{7}}. Reply here any time if you need help."
# RR-138: the combined message names the qualified person on its own line, as the separate policy message does.
_PERSON_LINE = "\n{{7}}"
# Exactly what posp_line prints: a known role, a name, and "ID" with the registration id. Nothing else fits.
_PERSON_REGEX = r"Qualified person \((?:" + "|".join(QUALIFIED_ROLES) + r")\): [^\n]+, ID [^\n]+"
_PERSON_PATTERN = {7: _PERSON_REGEX}
_ISSUED_TAIL_AFTER_PERSON = "\nRenewed through {{8}}. Reply here any time if you need help."
# The separate policy message with the same line, for the fallback when the combined message is refused.
_ISSUED_PERSON_LINE = "\n{{5}}"
_ISSUED_PERSON_PATTERN = {5: _PERSON_REGEX}
_ISSUED_TAIL_AFTER_ISSUED_PERSON = "\nRenewed through {{6}}. Reply here any time if you need help."
_PERSON_PARAMS = (("qualified person line", "Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001"), _P_DEALER)

TEMPLATE_SPECS: dict[str, tuple[CloudTemplate, ...]] = {
    "renewal_first": (
        CloudTemplate(
            "renewal_first", "renewal_first",
            "\n".join([_HELLO, "The insurance policy on your {{3}} {{4}}.",
                       "You bought this policy through {{5}}.", _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_ENDS, _P_DEALER), _ENDS, _REMINDER_BUTTONS,
        ),
    ),
    "renewal_followup": (
        CloudTemplate(
            "renewal_followup", "renewal_followup",
            "\n".join([_HELLO_AGAIN, "The insurance policy on your {{3}} {{4}}.",
                       "After the end date the car is not insured. The buttons below show your policy details, "
                       "or you can ask to be reminded later.", _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_ENDS), _ENDS, _REMINDER_BUTTONS,
        ),
    ),
    "renewal_last_week": (
        CloudTemplate(
            "renewal_last_week", "renewal_last_week",
            "\n".join([_HELLO, "The insurance policy on your {{3}} {{4}}.",
                       "No Claim Bonus is kept only if the policy is renewed within {{5}} of expiry.", _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_ENDS, _P_GRACE), _ENDS, _REMINDER_BUTTONS,
        ),
        # RR-142: owner whose bonus is already gone — no keep-NCB line.
        CloudTemplate(
            "renewal_last_week_no_ncb", "renewal_last_week",
            "\n".join([_HELLO, "The insurance policy on your {{3}} {{4}}.",
                       "After the end date the car is not insured.", _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_ENDS), _ENDS, _REMINDER_BUTTONS,
        ),
        # RR-169: countdown + rupee stake (lapsed rescue path can reuse last_week wording in tests).
        CloudTemplate(
            "renewal_last_week_countdown", "renewal_last_week",
            "\n".join([_HELLO, "The insurance policy on your {{3}} {{4}}.",
                       "You have {{5}} left to keep your {{6}} No Claim Bonus (about {{7}} on your renewal quote).",
                       _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_ENDS,
             ("days left for bonus", "12 days"), ("No Claim Bonus percent", "35%"),
             ("rupee value at stake", "₹3,500")), _ENDS, _REMINDER_BUTTONS,
        ),
        # RR-169: countdown when the current-insurer quote has no positive discount yet.
        CloudTemplate(
            "renewal_last_week_countdown_no_stake", "renewal_last_week",
            "\n".join([_HELLO, "The insurance policy on your {{3}} {{4}}.",
                       "You have {{5}} left to keep your {{6}} No Claim Bonus.",
                       _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_ENDS,
             ("days left for bonus", "12 days"), ("No Claim Bonus percent", "35%")),
            _ENDS, _REMINDER_BUTTONS,
        ),
    ),
    "renewal_lapsed": (
        CloudTemplate(
            "renewal_lapsed", "renewal_lapsed",
            "\n".join([_HELLO, "The insurance policy on your {{3}} ended on {{4}}, so the car is not insured now.",
                       "Third-party cover is required by law to drive.",
                       "No Claim Bonus is kept only if the policy is renewed within {{5}} of expiry; "
                       "your policy expired on {{6}}.",
                       "The buttons below show your policy details.", _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_DATE, _P_GRACE, _P_DATE), {}, _REMINDER_BUTTONS,
        ),
        # RR-169: days-left countdown and rupee stake from the owner's quote.
        CloudTemplate(
            "renewal_lapsed_countdown", "renewal_lapsed",
            "\n".join([_HELLO, "The insurance policy on your {{3}} ended on {{4}}, so the car is not insured now.",
                       "Third-party cover is required by law to drive.",
                       "You have {{5}} left to keep your {{6}} No Claim Bonus (about {{7}} on your renewal quote). "
                       "Your policy expired on {{8}}.",
                       "The buttons below show your policy details.", _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_DATE,
             ("days left for bonus", "12 days"), ("No Claim Bonus percent", "35%"),
             ("rupee value at stake", "₹3,500"), _P_DATE), {}, _REMINDER_BUTTONS,
        ),
        # RR-169: countdown without a positive rupee stake on the current-insurer quote.
        CloudTemplate(
            "renewal_lapsed_countdown_no_stake", "renewal_lapsed",
            "\n".join([_HELLO, "The insurance policy on your {{3}} ended on {{4}}, so the car is not insured now.",
                       "Third-party cover is required by law to drive.",
                       "You have {{5}} left to keep your {{6}} No Claim Bonus. "
                       "Your policy expired on {{7}}.",
                       "The buttons below show your policy details.", _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_DATE,
             ("days left for bonus", "12 days"), ("No Claim Bonus percent", "35%"),
             _P_DATE), {}, _REMINDER_BUTTONS,
        ),
        CloudTemplate(
            "renewal_lapsed_no_ncb", "renewal_lapsed",
            "\n".join([_HELLO, "The insurance policy on your {{3}} ended on {{4}}, so the car is not insured now.",
                       "Third-party cover is required by law to drive.",
                       "The buttons below show your policy details.", _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_DATE), {}, _REMINDER_BUTTONS,
        ),
        # RR-142 / RR-169: bonus window already ended.
        CloudTemplate(
            "renewal_lapsed_ncb_lost", "renewal_lapsed",
            "\n".join([_HELLO, "The insurance policy on your {{3}} ended on {{4}}, so the car is not insured now.",
                       "Third-party cover is required by law to drive.",
                       "The No Claim Bonus window for this policy has ended; your policy expired on {{5}}.",
                       "The buttons below show your policy details.", _STOP]),
            (_P_NAME, _P_PARTNER, _P_VEHICLE, _P_DATE, _P_DATE), {}, _REMINDER_BUTTONS,
        ),
    ),
    "payment_received": (
        CloudTemplate("payment_received", "payment_received", "Payment of {{1}} received. Reference {{2}}.",
                      (("amount", "₹12,345"), ("provider reference", "DEMO-PAY-000000"))),
    ),
    "policy_issued": (
        CloudTemplate("policy_issued_document", "policy_issued",
                      _ISSUED + " The policy document is attached." + _ISSUED_TAIL, _ISSUED_PARAMS,
                      quick_replies=(("report_claim", "Report a claim"),), document_header=True),
        CloudTemplate("policy_issued", "policy_issued", _ISSUED + _ISSUED_TAIL, _ISSUED_PARAMS,
                      quick_replies=(("report_claim", "Report a claim"),)),
        # RR-138: the same two, with the qualified person's line after the policy line. Needs Meta approval before live use.
        CloudTemplate("policy_issued_person_document", "policy_issued",
                      _ISSUED + " The policy document is attached." + _ISSUED_PERSON_LINE + _ISSUED_TAIL_AFTER_ISSUED_PERSON,
                      _ISSUED_PARAMS[:-1] + _PERSON_PARAMS, _ISSUED_PERSON_PATTERN,
                      quick_replies=(("report_claim", "Report a claim"),), document_header=True),
        CloudTemplate("policy_issued_person", "policy_issued",
                      _ISSUED + _ISSUED_PERSON_LINE + _ISSUED_TAIL_AFTER_ISSUED_PERSON,
                      _ISSUED_PARAMS[:-1] + _PERSON_PARAMS, _ISSUED_PERSON_PATTERN,
                      quick_replies=(("report_claim", "Report a claim"),)),
    ),
    # RR-96: the receipt and the policy message as one template, when the policy is issued in the same minute as the
    # payment. The wording is the two above joined by a line break, the policy's figures renumbered {{3}} to {{7}}.
    "payment_received_policy_issued": (
        CloudTemplate("payment_received_policy_issued_document", "payment_received_policy_issued",
                      _RECEIPT + "\n" + _ISSUED_AFTER_RECEIPT + " The policy document is attached." + _ISSUED_TAIL_AFTER_RECEIPT,
                      _RECEIPT_PARAMS + _ISSUED_PARAMS,
                      quick_replies=(("report_claim", "Report a claim"),), document_header=True),
        CloudTemplate("payment_received_policy_issued", "payment_received_policy_issued",
                      _RECEIPT + "\n" + _ISSUED_AFTER_RECEIPT + _ISSUED_TAIL_AFTER_RECEIPT,
                      _RECEIPT_PARAMS + _ISSUED_PARAMS,
                      quick_replies=(("report_claim", "Report a claim"),)),
        # RR-138: the same two, with the qualified person's line after the policy line. Needs Meta approval before live use.
        CloudTemplate("payment_received_policy_issued_person_document", "payment_received_policy_issued",
                      _RECEIPT + "\n" + _ISSUED_AFTER_RECEIPT + " The policy document is attached." + _PERSON_LINE
                      + _ISSUED_TAIL_AFTER_PERSON,
                      _RECEIPT_PARAMS + _ISSUED_PARAMS[:-1] + _PERSON_PARAMS, _PERSON_PATTERN,
                      quick_replies=(("report_claim", "Report a claim"),), document_header=True),
        CloudTemplate("payment_received_policy_issued_person", "payment_received_policy_issued",
                      _RECEIPT + "\n" + _ISSUED_AFTER_RECEIPT + _PERSON_LINE + _ISSUED_TAIL_AFTER_PERSON,
                      _RECEIPT_PARAMS + _ISSUED_PARAMS[:-1] + _PERSON_PARAMS, _PERSON_PATTERN,
                      quick_replies=(("report_claim", "Report a claim"),)),
    ),
    "payment_failed": (
        CloudTemplate("payment_failed", "payment_failed",
                      "The payment did not go through. No money was taken.\n"
                      "You can try again with the same payment link.",
                      url_button="Try payment again"),
    ),
    "payment_received_no_policy": (  # RR-104
        CloudTemplate("payment_received_no_policy", "payment_received_no_policy",
                      "Payment of {{1}} received. Reference {{2}}. This renewal was closed before the payment was "
                      "confirmed, so no policy has been issued. A member of the {{3}} team will contact you about "
                      "the payment.",
                      (("amount", "₹12,345"), ("provider reference", "DEMO-PAY-000000"), _P_PARTNER)),
    ),
    "payment_received_hold_ended": (  # RR-105
        CloudTemplate("payment_received_hold_ended", "payment_received_hold_ended",
                      "Payment of {{1}} received. Reference {{2}}. The price hold had ended before the payment was "
                      "confirmed, so no policy has been issued. A member of the {{3}} team will contact you about "
                      "the payment.",
                      (("amount", "₹12,345"), ("provider reference", "DEMO-PAY-000000"), _P_PARTNER)),
    ),
    "person_followup": (
        CloudTemplate("person_followup", "person_followup",
                      "Hi {{1}}, a member of the {{2}} team has an update on the renewal of your {{3}}. "
                      "Reply here to continue.",
                      (_P_NAME, _P_PARTNER, ("vehicle", "Sample Car"))),
    ),
    # RR-168: Section II mid-term add-on offer. Premium is always an insurer parameter, never invented here.
    "section_ii_offer": (
        CloudTemplate(
            "section_ii_offer", "section_ii_offer",
            "\n".join([
                "Hi {{1}}, this is Ria.",
                "Your {{2}} is on third-party cover with {{3}} today.",
                "You can add {{4}} (Section II) mid-term for {{5}} "
                "(premium set by your insurer; Halley does not price this).",
                "Reply YES to add it from the time of your reply, or tap Not now.",
                _STOP,
            ]),
            (
                _P_NAME,
                _P_VEHICLE,
                ("insurer name", "Sample Insurer"),
                ("section II cover label", "occupant cover"),
                ("insurer premium", "₹799"),
            ),
            quick_replies=(("section_ii:yes", "Yes, add cover"), ("section_ii:no", "Not now")),
        ),
    ),
}
"""Our template name to its Cloud templates (two where the wording has a variant). The wording is the
utility wording of app/channel/templates.py without its demo-only lines; the marketing wording
(RENEWALS_REMINDER_STYLE=marketing) is not mapped, so it is refused, not sent."""


def all_template_specs() -> list[CloudTemplate]:
    return [spec for variants in TEMPLATE_SPECS.values() for spec in variants]


def template_spec(cloud_name: str) -> CloudTemplate:
    for spec in all_template_specs():
        if spec.name == cloud_name:
            return spec
    raise KeyError(f"There is no Cloud template called {cloud_name!r}.")


def _pay_token(message: OutboundMessage) -> str:
    """The token at the end of a pay link on our public address; ChannelRefused for any other address."""
    from app.config import get_settings

    base = get_settings().public_base_url
    if not base or not str(base).startswith("https://"):
        raise ChannelRefused("A pay link in a template needs RENEWALS_PUBLIC_BASE_URL set to the public https address.")
    prefix = f"{str(base).rstrip('/')}/pay/"
    url = message.link_url or ""
    token = url[len(prefix):] if url.startswith(prefix) else ""
    if not token or "/" in token or "?" in token:
        raise ChannelRefused("The pay link is not on the public address the template was approved with.")
    return token


def match_template(message: OutboundMessage) -> tuple[CloudTemplate, list[str]]:
    """The approved Cloud template this message is, and its parameter values. ChannelRefused when none matches."""
    name = message.meta.template_name
    if message.category != "template" or not name or name not in TEMPLATE_SPECS:
        raise ChannelRefused(f"There is no approved template for {name or 'this message'}, so it is not sent.")
    taps = [(b.id, b.title) for b in message.buttons]
    for spec in TEMPLATE_SPECS[name]:
        if bool(message.document_url) != spec.document_header or taps != list(spec.quick_replies):
            continue
        if spec.url_button is not None:
            if not message.link_url or message.link_title != spec.url_button:
                continue
            _pay_token(message)
        elif message.link_url or message.rows:
            continue
        found = spec.regex().fullmatch(message.text)
        if found:
            return spec, list(found.groups())
    raise ChannelRefused(MISMATCH_REASON.format(name=name))


def build_template_payload(to: str, message: OutboundMessage, language: str) -> dict[str, Any]:
    """The Cloud API body for a template message: name, language and parameters in order."""
    spec, values = match_template(message)
    components: list[dict[str, Any]] = []
    if spec.document_header:
        document = {"link": message.document_url, "filename": message.document_name or "policy.pdf"}
        components.append({"type": "header", "parameters": [{"type": "document", "document": document}]})
    if values:
        components.append({"type": "body", "parameters": [{"type": "text", "text": v} for v in values]})
    for index, (button_id, _title) in enumerate(spec.quick_replies):
        components.append({"type": "button", "sub_type": "quick_reply", "index": str(index),
                           "parameters": [{"type": "payload", "payload": button_id}]})
    if spec.url_button is not None:
        components.append({"type": "button", "sub_type": "url", "index": str(len(spec.quick_replies)),
                           "parameters": [{"type": "text", "text": _pay_token(message)}]})
    template: dict[str, Any] = {"name": spec.name, "language": {"code": language}}
    if components:
        template["components"] = components
    return _envelope(to, "template", template)


def build_template_submission(cloud_name: str, *, language: str | None = None, base_url: str | None = None) -> dict[str, Any]:
    """The body to submit one template for approval. The category is the one we intend; Meta assigns its own."""
    from app.config import get_settings

    spec = template_spec(cloud_name)
    components: list[dict[str, Any]] = []
    if spec.document_header:
        # A sample document must be uploaded first and its handle given here (to confirm).
        components.append({"type": "HEADER", "format": "DOCUMENT",
                           "example": {"header_handle": ["SAMPLE-UPLOADED-DOCUMENT-HANDLE"]}})
    body: dict[str, Any] = {"type": "BODY", "text": spec.body}
    if spec.params:
        body["example"] = {"body_text": [[example for _label, example in spec.params]]}
    components.append(body)
    buttons: list[dict[str, Any]] = [{"type": "QUICK_REPLY", "text": title} for _id, title in spec.quick_replies]
    if spec.url_button is not None:
        base = (base_url or get_settings().public_base_url or "").rstrip("/")
        if not base.startswith("https://"):
            raise ValueError("A URL button needs the public https address (RENEWALS_PUBLIC_BASE_URL).")
        buttons.append({"type": "URL", "text": spec.url_button, "url": f"{base}/pay/{{{{1}}}}",
                        "example": [f"{base}/pay/SAMPLE-TOKEN"]})
    if buttons:
        components.append({"type": "BUTTONS", "buttons": buttons})
    return {
        "name": spec.name,
        "language": language or _env(LANGUAGE_ENV) or DEFAULT_LANGUAGE,
        "category": str(TEMPLATE_META[spec.source]["category"]).upper(),
        "components": components,
    }


def _template_state(conn: sqlite3.Connection, name: str, language: str) -> str | None:
    row = conn.execute("SELECT status FROM wa_cloud_templates WHERE name = ? AND language = ?", (name, language)).fetchone()
    return row["status"] if row is not None else None


def _upsert_template(conn: sqlite3.Connection, name: str, language: str, **values: Any) -> None:
    conn.execute(
        "INSERT INTO wa_cloud_templates (name, language, updated_at) VALUES (?, ?, ?) ON CONFLICT (name, language) DO NOTHING",
        (name, language, clock.iso()),
    )
    for column, value in values.items():
        if column in ("status", "quality", "reason"):
            conn.execute(
                f"UPDATE wa_cloud_templates SET {column} = ?, updated_at = ? WHERE name = ? AND language = ?",
                (value, clock.iso(), name, language),
            )


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------


@dataclass
class _Answer:
    outcome: str  # "ok", "refused", "unknown"
    data: Any = None
    reason: str = ""
    code: int | None = None


def _refusal_reason(status: int, code: int | None) -> str:
    if code in WINDOW_ERROR_CODES:
        return WINDOW_CLOSED_REASON
    if code in OPT_OUT_ERROR_CODES:
        return SUPPRESSED_REASON
    if status == 429 or code in RATE_LIMIT_ERROR_CODES:
        return RATE_LIMIT_REASON
    if status in (401, 403) or code in TOKEN_ERROR_CODES:
        return f"The Cloud API did not accept the access token in {TOKEN_ENV}; the message was not sent."
    if code is not None and 132000 <= code <= 132999:
        return f"The Cloud API refused the template (error {code}); the message was not sent."
    return f"The Cloud API refused the message (HTTP {status}, error {code}); the message was not sent."


def _call(config: CloudConfig, method: str, path: str, payload: Any = None) -> _Answer:
    """One request, never repeated. The token goes only into the Authorization header."""
    url = f"{config.api_base}/{config.api_version}/{path}"
    headers = {"Authorization": f"Bearer {config.token}"}
    try:
        with httpx.Client(timeout=config.timeout, trust_env=not _is_loopback(config.api_base)) as client:
            response = client.request(method, url, json=payload, headers=headers)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return _Answer("refused", reason=NOT_REACHED_REASON)  # the request never went
    except httpx.TransportError as error:
        log.warning("Cloud API call ended without a clear answer (%s); not retried.", type(error).__name__)
        return _Answer("unknown", reason=type(error).__name__)
    return _answer_from(response)


def _answer_from(response: httpx.Response) -> _Answer:
    """What one answer of the service means: ok, refused (nothing was sent) or unknown (5xx)."""
    try:
        data = response.json()
    except ValueError:
        data = None
    if response.is_success:
        return _Answer("ok", data=data)
    if response.status_code >= 500:
        log.warning("Cloud API answered HTTP %s; the outcome is unknown and the call is not retried.", response.status_code)
        return _Answer("unknown", reason=f"HTTP {response.status_code}")
    code = None
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        code = _sqlite_int(data["error"].get("code"))
    return _Answer("refused", reason=_refusal_reason(response.status_code, code), code=code)


# --------------------------------------------------------------------------
# The channel
# --------------------------------------------------------------------------


class WhatsAppCloudChannel:
    """A ``Channel`` that sends through the Cloud API. Holds no state; reads its settings on each send."""

    def send(self, conn: sqlite3.Connection, renewal_id: int, message: OutboundMessage) -> int:
        """Check, store, send once and return the message id. Raises ChannelLimitError or ChannelRefused
        and stores nothing; an ambiguous outcome is stored as ``unknown`` and not retried. Never commits."""
        validate(message)
        renewal = _renewal(conn, renewal_id)
        number = to_wa_number(renewal["mobile"])
        ensure_tables(conn)
        _check_opt_out(conn, renewal, number, message)
        language = _env(LANGUAGE_ENV) or DEFAULT_LANGUAGE
        if message.category == "session":
            if not window_open(conn, renewal):
                raise ChannelRefused(WINDOW_CLOSED_REASON)
            payload = build_session_payload(number, message)
        else:
            spec, _values = match_template(message)
            state = _template_state(conn, spec.name, language)
            if state in BLOCKED_TEMPLATE_STATUSES:
                raise ChannelRefused(f"The template {spec.name} ({language}) is {state} at Meta, so it is not sent.")
            payload = build_template_payload(number, message, language)
        config = load_config()
        if is_synthetic_number(number) and not _is_loopback(config.api_base):
            raise ChannelRefused(SYNTHETIC_REASON)

        message_id = _store(conn, renewal_id, message)
        conn.execute(
            "INSERT INTO wa_cloud_outbound (message_id, renewal_id, to_number, status, sent_at) VALUES (?, ?, ?, 'sending', ?)",
            (message_id, renewal_id, number, clock.iso()),
        )
        payload["biz_opaque_callback_data"] = f"msg:{message_id}"
        answer = _call(config, "POST", f"{config.phone_number_id}/messages", payload)

        if answer.outcome == "ok":
            wamid = _wamid(answer.data)
            if wamid:
                conn.execute("UPDATE wa_cloud_outbound SET wamid = ?, status = 'sent', status_at = ? WHERE message_id = ?",
                             (wamid, clock.iso(), message_id))
                conn.execute("UPDATE messages SET status = 'sent' WHERE id = ?", (message_id,))
                return message_id
            answer = _Answer("unknown", reason="no message id in the answer")
        if answer.outcome == "unknown":
            conn.execute("UPDATE wa_cloud_outbound SET status = 'unknown', status_at = ? WHERE message_id = ?",
                         (clock.iso(), message_id))
            conn.execute("UPDATE messages SET status = 'unknown' WHERE id = ?", (message_id,))
            log.warning("Message %s for renewal %s: outcome unknown (%s); kept as unknown, not retried.",
                        message_id, renewal_id, answer.reason)
            return message_id
        conn.execute("DELETE FROM wa_cloud_outbound WHERE message_id = ?", (message_id,))
        conn.execute("DELETE FROM messages WHERE id = ?", (message_id,))
        log.info("Message for renewal %s refused by the Cloud API (error %s).", renewal_id, answer.code)
        raise ChannelRefused(answer.reason)


def _wamid(data: Any) -> str | None:
    try:
        value = data["messages"][0]["id"]
    except (KeyError, IndexError, TypeError):
        return None
    return str(value) if value else None


def _store(conn: sqlite3.Connection, renewal_id: int, message: OutboundMessage) -> int:
    """The ``messages`` row, as the simulator writes it, with status ``sending`` until the service answers."""
    meta = message.meta
    cursor = conn.execute(
        "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, template_name,"
        " tool_calls, sources, status, at) VALUES (?, 'out', ?, ?, ?, ?, ?, ?, ?, 'sending', ?)",
        (renewal_id, message.kind, message.category, to_json(message.body()), meta.answered_by, meta.template_name,
         to_json(meta.tool_calls), to_json(meta.sources), clock.iso()),
    )
    return int(cursor.lastrowid)


def delivery_record(conn: sqlite3.Connection, message_id: int) -> dict[str, Any] | None:
    """What the Cloud API told us about one sent message: id, status, price category, billable, error."""
    ensure_tables(conn)
    row = conn.execute("SELECT * FROM wa_cloud_outbound WHERE message_id = ?", (message_id,)).fetchone()
    if row is None:
        return None
    record = dict(row)
    record["billable"] = None if record["billable"] is None else bool(record["billable"])
    record.pop("to_number", None)
    return record


def submit_template(conn: sqlite3.Connection, cloud_name: str, *, language: str | None = None) -> dict[str, Any]:
    """Submit one template for approval (once; never repeated) and record it as the service answered."""
    config = load_config(need_business_account=True)
    payload = build_template_submission(cloud_name, language=language or config.language)
    answer = _call(config, "POST", f"{config.business_account_id}/message_templates", payload)
    if answer.outcome != "ok" or not isinstance(answer.data, dict):
        raise ChannelRefused(answer.reason or "The template submission had no clear answer; check before submitting again.")
    with transaction(conn):
        ensure_tables(conn)
        _upsert_template(conn, payload["name"], payload["language"], status=str(answer.data.get("status") or "PENDING"))
    return answer.data


# --------------------------------------------------------------------------
# Webhooks
# --------------------------------------------------------------------------


def verify_signature(headers: Mapping[str, str], raw_body: bytes) -> bool:
    """Is ``X-Hub-Signature-256`` the HMAC-SHA256 of the raw body under the app secret? Constant-time compare."""
    secret = _env(APP_SECRET_ENV)
    if secret is None:
        return False
    sent = next((str(v) for k, v in headers.items() if str(k).lower() == SIGNATURE_HEADER), "")
    if not sent.startswith(SIGNATURE_PREFIX):
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sent[len(SIGNATURE_PREFIX):].strip().lower().encode("ascii", "replace"), expected.encode("ascii"))


def verify_subscription(params: Mapping[str, str]) -> str | None:
    """The answer to Meta's subscription check (GET): the challenge when the verify token is ours, else None."""
    ours = _env(VERIFY_TOKEN_ENV)
    if ours is None or params.get("hub.mode") != "subscribe":
        return None
    given = str(params.get("hub.verify_token") or "")
    if not hmac.compare_digest(given.encode("utf-8"), ours.encode("utf-8")):
        return None
    return str(params.get("hub.challenge") or "") or None


@dataclass
class InboundEvent:
    """One new owner message for the engine. ``message`` is None for a type we do not read (``unsupported_type``)."""

    renewal_id: int
    wamid: str
    message: InboundMessage | None
    unsupported_type: str | None
    at: datetime | None


@dataclass
class WebhookResult:
    inbound: list[InboundEvent] = field(default_factory=list)
    statuses: int = 0
    duplicates: int = 0
    ignored: int = 0
    other: int = 0


def _meta_time(value: Any) -> datetime | None:
    try:
        return clock.to_ist(datetime.fromtimestamp(int(value), tz=timezone.utc))
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _renewal_for(conn: sqlite3.Connection, number: str) -> int | None:
    """The renewal for an owner's number: an open one first, then the newest."""
    if not (number.isascii() and number.isdigit()):
        return None
    row = conn.execute(
        "SELECT id FROM renewals WHERE replace(replace(mobile, '+', ''), ' ', '') = ?"
        " ORDER BY (state = 'closed'), id DESC LIMIT 1",
        (number,),
    ).fetchone()
    return int(row["id"]) if row is not None else None


SQLITE_INT_MAX = 2**63 - 1


def _sqlite_int(value: Any) -> int | None:
    """A whole number from outside (an int, or plain ASCII digits) that SQLite can hold: 0 to 2**63 - 1.

    Anything else (a bool, a negative or larger number, a float, non-ASCII digits such as '²') is treated as
    absent, so binding it can never raise OverflowError or ValueError.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        if not (value.isascii() and value.isdigit()) or len(value) > len(str(SQLITE_INT_MAX)):
            return None
        value = int(value)
    if isinstance(value, int) and 0 <= value <= SQLITE_INT_MAX:
        return value
    return None


def _text(value: Any) -> str | None:
    """A JSON string as text; anything else (a number, a list, null) is not stored."""
    return value if isinstance(value, str) else None


def _obj(value: Any) -> dict[str, Any]:
    """``value`` when it is a JSON object, else an empty one: a signed body of the wrong shape is ignored, not a crash."""
    return value if isinstance(value, dict) else {}


def _objects(value: Any) -> list[dict[str, Any]]:
    """The JSON objects in ``value`` when it is a list; anything else gives none."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _to_inbound(item: Mapping[str, Any]) -> tuple[InboundMessage | None, str | None]:
    kind = _text(item.get("type")) or ""
    try:
        if kind == "text" and isinstance(_obj(item.get("text")).get("body"), str):
            return InboundMessage(kind="text", text=_obj(item.get("text"))["body"][:MAX_OWNER_TEXT]), None
        if kind == "interactive":
            interactive = _obj(item.get("interactive"))
            sub = interactive.get("type")
            if sub in ("button_reply", "list_reply"):
                tap = _obj(interactive.get(sub))
                return InboundMessage(kind="button" if sub == "button_reply" else "list",
                                      id=str(tap.get("id") or ""), text=str(tap.get("title") or "")[:MAX_OWNER_TEXT]), None
        if kind == "button":  # a quick-reply tap on a template
            tap = _obj(item.get("button"))
            return InboundMessage(kind="button", id=str(tap.get("payload") or ""),
                                  text=str(tap.get("text") or "")[:MAX_OWNER_TEXT]), None
    except ValueError:  # a tap with no id: never guessed
        pass
    return None, kind or "unknown"


def _inbound(conn: sqlite3.Connection, item: Mapping[str, Any], result: WebhookResult) -> None:
    wamid = _text(item.get("id")) or ""
    renewal_id = _renewal_for(conn, _text(item.get("from")) or "")
    if not wamid or renewal_id is None:
        result.ignored += 1
        return
    at = _meta_time(item.get("timestamp"))
    cursor = conn.execute(
        "INSERT OR IGNORE INTO wa_cloud_inbound (wamid, renewal_id, kind, meta_at, received_at) VALUES (?, ?, ?, ?, ?)",
        (wamid, renewal_id, _text(item.get("type")) or "unknown", clock.iso(at) if at else None, clock.iso()),
    )
    if cursor.rowcount == 0:
        result.duplicates += 1
        return
    message, unsupported = _to_inbound(item)
    result.inbound.append(InboundEvent(renewal_id, wamid, message, unsupported, at))


def _status(conn: sqlite3.Connection, item: Mapping[str, Any], result: WebhookResult) -> None:
    wamid = _text(item.get("id")) or ""
    status = _text(item.get("status")) or ""
    row = conn.execute("SELECT * FROM wa_cloud_outbound WHERE wamid = ?", (wamid,)).fetchone() if wamid else None
    callback = _text(item.get("biz_opaque_callback_data")) or ""
    number = callback[4:]
    callback_id = _sqlite_int(number) if callback.startswith("msg:") else None
    if row is None and wamid and callback_id is not None:
        row = conn.execute("SELECT * FROM wa_cloud_outbound WHERE message_id = ? AND wamid IS NULL",
                           (callback_id,)).fetchone()
        if row is not None:
            conn.execute("UPDATE wa_cloud_outbound SET wamid = ? WHERE message_id = ?", (wamid, row["message_id"]))
    if row is None or status not in (*STATUS_RANK, "failed"):
        result.ignored += 1
        return
    at = _meta_time(item.get("timestamp"))
    cursor = conn.execute("INSERT OR IGNORE INTO wa_cloud_status_events (message_id, status, meta_at) VALUES (?, ?, ?)",
                          (row["message_id"], status, clock.iso(at) if at else None))
    if cursor.rowcount == 0:
        result.duplicates += 1
        return
    result.statuses += 1
    message_id = row["message_id"]

    pricing = _obj(item.get("pricing"))
    if pricing:
        billable = pricing.get("billable")  # only a real boolean counts: this feeds the cost screen
        conn.execute(
            "UPDATE wa_cloud_outbound SET pricing_category = ?, pricing_model = ?, pricing_type = ?, billable = ?"
            " WHERE message_id = ?",
            (_text(pricing.get("category")), _text(pricing.get("pricing_model")), _text(pricing.get("type")),
             int(billable) if isinstance(billable, bool) else None, message_id),
        )

    current = row["status"]
    if status == "failed":
        moves = current not in ("delivered", "read")
        errors = _objects(item.get("errors"))
        error = errors[0] if errors else {}
        code = _sqlite_int(error.get("code"))
        conn.execute("UPDATE wa_cloud_outbound SET error_code = ?, error_title = ? WHERE message_id = ?",
                     (code, (_text(error.get("title")) or "")[:200] or None, message_id))
        if code in OPT_OUT_ERROR_CODES:
            conn.execute("INSERT OR IGNORE INTO wa_cloud_suppressed (number, error_code, at) VALUES (?, ?, ?)",
                         (row["to_number"], code, clock.iso()))
    else:
        moves = current != "failed" and STATUS_RANK[status] > STATUS_RANK.get(current, 0)
    if moves:
        conn.execute("UPDATE wa_cloud_outbound SET status = ?, status_at = ? WHERE message_id = ?",
                     (status, clock.iso(at) if at else clock.iso(), message_id))
        conn.execute("UPDATE messages SET status = ? WHERE id = ?", (status, message_id))


def process_webhook(conn: sqlite3.Connection, headers: Mapping[str, str], raw_body: bytes) -> WebhookResult:
    """Verify, then apply one webhook delivery in one transaction (joins an open one; else commits).

    Raises WebhookRejected, storing nothing, when the signature does not verify or the body is not
    JSON. Returns the new owner messages for the engine (``handle_inbound``) and the counts.
    """
    if not verify_signature(headers, raw_body):
        raise WebhookRejected("The webhook signature does not verify.")
    try:
        document = json.loads(raw_body)
    except ValueError:
        raise WebhookRejected("The webhook body is not JSON.") from None
    if not isinstance(document, dict):
        raise WebhookRejected("The webhook body is not a JSON object.")

    result = WebhookResult()
    with transaction(conn):
        ensure_tables(conn)
        entries = document.get("entry")
        if not isinstance(entries, list):
            result.ignored += 1
            entries = []
        for entry in entries:
            changes = _obj(entry).get("changes")
            if not isinstance(changes, list) or not changes:
                result.ignored += 1
                continue
            for change in changes:
                change = _obj(change)
                name, value = change.get("field"), change.get("value")
                if not isinstance(value, dict):
                    result.ignored += 1
                elif name == "messages":
                    for key, handle in (("messages", _inbound), ("statuses", _status)):
                        raw = value.get(key)
                        items = _objects(raw)
                        result.ignored += (len(raw) if isinstance(raw, list) else int(raw is not None)) - len(items)
                        for item in items:
                            handle(conn, item, result)
                elif name in ("message_template_status_update", "message_template_quality_update"):
                    template, language = value.get("message_template_name"), value.get("message_template_language")
                    if not (isinstance(template, str) and template and isinstance(language, str) and language):
                        result.ignored += 1
                    elif name == "message_template_status_update":
                        _upsert_template(conn, template, language, status=_text(value.get("event")),
                                         reason=_text(value.get("reason")))
                        result.other += 1
                    else:
                        _upsert_template(conn, template, language, quality=_text(value.get("new_quality_score")))
                        result.other += 1
                elif name == "phone_number_quality_update" and isinstance(value.get("display_phone_number"), str):
                    conn.execute(
                        "INSERT INTO wa_cloud_number_quality (display_phone_number, event, current_limit, updated_at)"
                        " VALUES (?, ?, ?, ?) ON CONFLICT (display_phone_number) DO UPDATE SET event = excluded.event,"
                        " current_limit = excluded.current_limit, updated_at = excluded.updated_at",
                        (value["display_phone_number"], _text(value.get("event")), _text(value.get("current_limit")),
                         clock.iso()),
                    )
                    result.other += 1
                else:
                    result.ignored += 1
    return result


def quality_status(conn: sqlite3.Connection) -> dict[str, Any]:
    """Template status and quality and the number's rating, with plain warnings, for the console (C-15)."""
    ensure_tables(conn)
    templates = [
        {"name": r["name"], "language": r["language"], "status": r["status"], "quality": r["quality"], "reason": r["reason"]}
        for r in conn.execute("SELECT * FROM wa_cloud_templates ORDER BY name, language")
    ]
    number_row = conn.execute("SELECT * FROM wa_cloud_number_quality ORDER BY updated_at DESC LIMIT 1").fetchone()
    number = None
    if number_row is not None:
        number = {"display_phone_number": number_row["display_phone_number"], "event": number_row["event"],
                  "current_limit": number_row["current_limit"]}
    warnings = [f"Template {t['name']} ({t['language']}) is {t['status']}." for t in templates
                if t["status"] in BLOCKED_TEMPLATE_STATUSES - {"PENDING"}]
    warnings += [f"Template {t['name']} ({t['language']}) quality is {t['quality']}." for t in templates
                 if t["quality"] in ("RED", "YELLOW")]
    if number and number["event"] in ("FLAGGED", "DOWNGRADE"):
        warnings.append(f"The business number is {number['event']} (limit {number['current_limit']}).")
    return {"templates": templates, "number": number, "warnings": warnings}
