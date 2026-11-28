"""Structured JSON logs for a hosted run (RR-23, T-45). Off by default; on with ``RENEWALS_JSON_LOGS=1``.

One JSON object per line on stderr (or the stream given), so a log shipper can forward it to a store in India
(``deploy/logging/``). The line never carries:

* message text: an argument interpolated into the log template is kept only when it is a number, a boolean or a
  short identifier without spaces (``RN-0001``, ``reminded``); anything else becomes ``[withheld]``. Extra fields
  that hold content (``text``, ``body``, ``reply`` and the rest of ``CONTENT_FIELDS``) are dropped;
* owner phone numbers: ``+91`` numbers and any run of ten or more digits are masked;
* secrets: key-shaped strings, bearer tokens, private-key blocks and the current value of every secret-named
  environment variable (``*_KEY``, ``*_SECRET``, ``*_TOKEN``, ``*_PASSWORD``, ``*ACCESS_CODE``) are masked;
* exception messages: an exception keeps its type and its frames (file, line, function), not its text.

Limit: the log template itself (the first argument to ``log.info``) is trusted as developer prose. Pass owner words
as arguments, never inside an f-string template. Phone and secret masking still applies to the template.

Hook (owned elsewhere): ``app/__main__.py`` calls ``configure_from_env()`` after ``logging.basicConfig``; see
``docs/hosting/README.md``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import traceback
from datetime import datetime, timezone, timedelta
from typing import IO, Any

SWITCH = "RENEWALS_JSON_LOGS"
WITHHELD = "[withheld]"
PHONE_MASK = "[phone]"
SECRET_MASK = "[secret]"
IST = timezone(timedelta(hours=5, minutes=30))

# Extra fields whose value is content written by or for an owner. Dropped, never logged.
CONTENT_FIELDS = frozenset({
    "text", "body", "message", "message_text", "owner_text", "reply", "reply_text", "draft", "prompt", "completion",
    "content", "note", "notes", "transcript", "caption", "name", "owner_name", "address", "email",
})
# Extra fields that hold a phone number or a secret: kept as a mask so the line still shows the field was there.
_MASKED_FIELDS = re.compile(r"(?i)(phone|mobile|msisdn|^to$|^from$|key|secret|token|password|access_code|authorization)")
_SECRET_ENV = re.compile(r"(?:KEY|SECRET|TOKEN|PASSWORD|ACCESS_CODE)$")
_SAFE_ARG = re.compile(r"^[A-Za-z0-9_.:/@#-]{1,64}$")

_KEY_SHAPES = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.DOTALL),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{12,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]+"),
    re.compile(r"\bey[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]+"),  # JWT-shaped
]
_PHONES = [
    re.compile(r"\+\s?91[\d\s-]{8,}\d"),
    re.compile(r"(?<!\d)\d{10,}(?!\d)"),
]

# Attributes every LogRecord has; anything else on a record came from ``extra=``.
_STANDARD = set(vars(logging.LogRecord("x", 0, "x", 0, "x", None, None))) | {"message", "asctime", "taskName"}
_TRUE = {"1", "on", "true", "yes", "json"}


def enabled() -> bool:
    """True when ``RENEWALS_JSON_LOGS`` asks for JSON logs."""
    return os.environ.get(SWITCH, "").strip().lower() in _TRUE


def _secret_values() -> list[str]:
    values = [v for k, v in os.environ.items() if _SECRET_ENV.search(k.upper()) and v and len(v) >= 4]
    return sorted(set(values), key=len, reverse=True)


def redact(text: str) -> str:
    """The text with secret values, key-shaped strings and phone numbers masked."""
    for value in _secret_values():
        text = text.replace(value, SECRET_MASK)
    for pattern in _KEY_SHAPES:
        text = pattern.sub(SECRET_MASK, text)
    for pattern in _PHONES:
        text = pattern.sub(PHONE_MASK, text)
    return text


def _safe_arg(value: Any) -> Any:
    """A log argument kept as is when it cannot be free text, else ``[withheld]``."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str) and _SAFE_ARG.match(value):
        return value
    return WITHHELD


def _render(record: logging.LogRecord) -> str:
    template = str(record.msg)
    args = record.args
    try:
        if isinstance(args, dict):
            text = template % {k: _safe_arg(v) for k, v in args.items()}
        elif args:
            text = template % tuple(_safe_arg(a) for a in args)
        else:
            text = template
    except (TypeError, ValueError, KeyError):
        text = template + " " + WITHHELD
    return redact(text)


def _field(key: str, value: Any) -> Any:
    if _MASKED_FIELDS.search(key):
        return SECRET_MASK if not re.search(r"(?i)phone|mobile|msisdn|^to$|^from$", key) else PHONE_MASK
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if isinstance(value, str):
        return redact(value) if _SAFE_ARG.match(value) else WITHHELD
    return WITHHELD


class JsonFormatter(logging.Formatter):
    """One redacted JSON object per record."""

    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, IST).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": _render(record),
        }
        for key, value in vars(record).items():
            if key in _STANDARD or key.startswith("_") or key in out or key.lower() in CONTENT_FIELDS:
                continue
            out[key] = _field(key, value)
        if record.exc_info and record.exc_info[0] is not None:
            exc_type, _exc, tb = record.exc_info
            out["exc_type"] = exc_type.__name__
            out["exc_frames"] = [redact(f"{os.path.basename(f.filename)}:{f.lineno}:{f.name}")
                                 for f in traceback.extract_tb(tb)]
        return json.dumps(out, ensure_ascii=False, default=lambda _v: WITHHELD)


_UVICORN = ("uvicorn", "uvicorn.error", "uvicorn.access")


def configure(stream: IO[str] | None = None, level: int = logging.INFO) -> None:
    """Send every log record (the app's and uvicorn's) through one JSON handler."""
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in _UVICORN:
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = True


def configure_from_env(stream: IO[str] | None = None) -> bool:
    """Configure JSON logs when the switch is on. Returns whether it did; with the switch off nothing changes."""
    if not enabled():
        return False
    configure(stream)
    return True
