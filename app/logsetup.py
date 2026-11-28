"""Structured JSON logs for a hosted run (RR-23, T-45). Off by default; on with ``RENEWALS_JSON_LOGS=1``.

One JSON object per line on stderr (or the stream given), so a log shipper can forward it to a store in India
(``deploy/logging/``). The line never carries:

* message text: an argument interpolated into the log template is kept only when it is a number, a boolean or a
  short identifier without spaces or ``@`` that is not a capitalised single word (``RN-0001`` and ``reminded`` pass;
  ``Nahi``, ``Rohan`` and email addresses become ``[withheld]``). A message that is not a string reads ``[withheld]``.
  Extra fields that hold content (``CONTENT_FIELDS``, or a name with a part such as ``owner``, ``customer``,
  ``message``, ``reply``, ``text`` or ``name``) are dropped;
* owner phone numbers: ``+91`` numbers, any run of ten or more digits, and ten digits split into groups of 3 or more
  (or into single digits) by up to three separator characters (space, ``.``, ``-``, dashes, ``/``, ``_``, brackets,
  ``+``), with an optional ``+91``, ``91`` or ``0`` prefix, are masked. The split form is found by a linear scan,
  not a backtracking pattern, so a long run of digits costs one pass;
* secrets: key-shaped strings, bearer tokens, private-key blocks, ``user:password@`` in any URL (up to the last ``@``),
  ``password=``, ``pwd=``, ``secret=``, ``token=`` and ``api_key=`` values, the current value
  of every secret-named environment variable (``*_KEY``, ``*_SECRET``, ``*_TOKEN``, ``*_PASSWORD``, ``*ACCESS_CODE``)
  and of every ``*_URL`` / ``*_DSN`` / ``*_URI`` variable that carries credentials (and its bare password) are masked;
* exception messages: an exception keeps its type and its frames (file, line, function), not its text;
* the raw record on an error: a record that cannot be formatted becomes a ``[withheld]`` line naming only the error
  type (``log_error``), and a failed write never falls back to logging's own stderr dump of template and arguments.

Limits: a single lower-case word given as an argument (``haan``) passes as an identifier. The log template itself
(the first argument to ``log.info``) is trusted as developer prose. Pass owner words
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
# Extra-field names that hold owner content by their parts (owner_message, customer_name, reply_body ...): dropped too.
_CONTENT_PARTS = re.compile(r"(?i)owner|customer|message|reply|text|body|name|email|address|transcript|content")
_SECRET_ENV = re.compile(r"(?:KEY|SECRET|TOKEN|PASSWORD|ACCESS_CODE)$")
# Variables that may carry credentials inside a connection string; their value is masked when it holds user:pass@.
_CREDENTIAL_URL_ENV = re.compile(r"(?:_URL|_DSN|_URI)$")
# A short identifier: no spaces and no "@" (so no email address and no user@host).
_SAFE_ARG = re.compile(r"^[A-Za-z0-9_.:/#-]{1,64}$")
# A single word with a capital letter (Nahi, Haan, Rohan) reads as owner words or a name: withheld.
_CAPITALISED_WORD = re.compile(r"^[A-Za-z]*[A-Z][A-Za-z]*$")

_KEY_SHAPES = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.DOTALL),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{12,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]+"),
    re.compile(r"\bey[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]+"),  # JWT-shaped
]
# user:password@ inside a URL or connection string.
_URL_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)[^\s/:@]{1,256}:[^\s/]{0,512}@")
# key=value secrets (libpq keyword form, query strings): the value is masked.
_KEY_VALUE_SECRET = re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api_key|apikey)(\s*=\s*)[^\s&;,]+")
_PHONES = [
    re.compile(r"\+\s?91[\d\s-]{8,}\d"),
    re.compile(r"(?<!\d)\d{10,}(?!\d)"),
]
# Ten digits split into groups by short runs of separators, with an optional +91 / 91 / 0 prefix group:
# 00000-00117, 00000 - 00117, 00000/00117, (+91) 00000 00117, 0 0 0 0 0 0 0 1 1 7. Found by a linear scan, never by a
# backtracking pattern: a long run of digits or separators must not cost more than a pass over the text.
_PHONE_SEPARATORS = frozenset(" .-_/()+\u2010\u2011\u2012\u2013\u2014\u2212")
_PHONE_PREFIXES = {"91", "0", "091"}
_MAX_SEPARATOR_RUN = 3
_MAX_DIGITS = 13  # longest prefix plus ten digits


def _digit_groups(text: str) -> list[tuple[int, int]]:
    """(start, end) of every run of ASCII digits, in one pass."""
    groups, i, n = [], 0, len(text)
    while i < n:
        if "0" <= text[i] <= "9":
            j = i
            while j < n and "0" <= text[j] <= "9":
                j += 1
            groups.append((i, j))
            i = j
        else:
            i += 1
    return groups


def _spells_ten(lengths: list[int]) -> bool:
    if len(lengths) < 2 or sum(lengths) != 10:
        return False
    return all(n >= 3 for n in lengths) or all(n == 1 for n in lengths)


def _is_phone(lengths: list[int], first: str) -> bool:
    """Ten digits in groups of 3 or more (or all single digits), with or without a leading +91 / 91 / 0 group."""
    if _spells_ten(lengths):
        return True
    return len(lengths) > 1 and first in _PHONE_PREFIXES and _spells_ten(lengths[1:])


def _mask_split_phones(text: str) -> str:
    """Mask chains of digit groups that spell a phone number. Linear: each start looks at most a few groups ahead."""
    groups = _digit_groups(text)
    joined = [True] * len(groups)  # joined[k]: group k follows group k-1 across a short separator-only gap
    for k in range(1, len(groups)):
        gap = text[groups[k - 1][1]:groups[k][0]]
        joined[k] = 0 < len(gap) <= _MAX_SEPARATOR_RUN and all(ch in _PHONE_SEPARATORS for ch in gap)
    spans, k = [], 0
    while k < len(groups):
        lengths, found, j = [], None, k
        while j < len(groups) and (j == k or joined[j]):
            lengths.append(groups[j][1] - groups[j][0])
            if sum(lengths) > _MAX_DIGITS:
                break
            if _is_phone(lengths, text[groups[k][0]:groups[k][1]]):
                found = j
            j += 1
        if found is None:
            k += 1
            continue
        spans.append((groups[k][0], groups[found][1]))
        k = found + 1
    for a, b in reversed(spans):
        text = text[:a] + PHONE_MASK + text[b:]
    return text


# Attributes every LogRecord has; anything else on a record came from ``extra=``.
_STANDARD = set(vars(logging.LogRecord("x", 0, "x", 0, "x", None, None))) | {"message", "asctime", "taskName"}
_TRUE = {"1", "on", "true", "yes", "json"}


def enabled() -> bool:
    """True when ``RENEWALS_JSON_LOGS`` asks for JSON logs."""
    return os.environ.get(SWITCH, "").strip().lower() in _TRUE


def _secret_values() -> list[str]:
    values = [v for k, v in os.environ.items() if _SECRET_ENV.search(k.upper()) and v and len(v) >= 4]
    for k, v in os.environ.items():
        m = _URL_CREDENTIALS.search(v) if _CREDENTIAL_URL_ENV.search(k.upper()) and v else None
        if m:
            values.append(v)
            password = m.group()[len(m.group(1)):-1].split(":", 1)[1]
            if len(password) >= 4:
                values.append(password)  # the bare password, should it appear without its URL
    return sorted(set(values), key=len, reverse=True)


def redact(text: str) -> str:
    """The text with secret values, key-shaped strings and phone numbers masked."""
    for value in _secret_values():
        text = text.replace(value, SECRET_MASK)
    for pattern in _KEY_SHAPES:
        text = pattern.sub(SECRET_MASK, text)
    text = _URL_CREDENTIALS.sub(lambda m: m.group(1) + SECRET_MASK + "@", text)
    text = _KEY_VALUE_SECRET.sub(lambda m: m.group(1) + m.group(2) + SECRET_MASK, text)
    text = _mask_split_phones(text)
    for pattern in _PHONES:
        text = pattern.sub(PHONE_MASK, text)
    return text


def _identifier(value: str) -> bool:
    """True for a short identifier that cannot be owner words: no spaces, no @, not a capitalised single word."""
    return bool(_SAFE_ARG.match(value)) and not _CAPITALISED_WORD.match(value)


def _safe_arg(value: Any) -> Any:
    """A log argument kept as is when it cannot be free text, else ``[withheld]``."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str) and _identifier(value):
        return value
    return WITHHELD


def _render(record: logging.LogRecord) -> str:
    if not isinstance(record.msg, str):
        return WITHHELD  # log.info({...}) or an object: its repr could carry anything
    template = record.msg
    args = record.args
    try:
        if isinstance(args, dict):
            text = template % {k: _safe_arg(v) for k, v in args.items()}
        elif args:
            text = template % tuple(_safe_arg(a) for a in args)
        else:
            text = template
    except Exception:  # noqa: BLE001  any formatting error (OverflowError from "%d" % inf, ...) fails closed
        text = template + " " + WITHHELD
    return redact(text)


def _field(key: str, value: Any) -> Any:
    if _MASKED_FIELDS.search(key):
        return SECRET_MASK if not re.search(r"(?i)phone|mobile|msisdn|^to$|^from$", key) else PHONE_MASK
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if isinstance(value, str):
        return redact(value) if _identifier(value) else WITHHELD
    return WITHHELD


class JsonFormatter(logging.Formatter):
    """One redacted JSON object per record."""

    def format(self, record: logging.LogRecord) -> str:
        """The redacted line; on any error a withheld line naming only the error type. Never the raw record."""
        try:
            return self._format(record)
        except Exception as error:  # noqa: BLE001  fail closed: logging's own fallback would print the raw arguments
            return _withheld_line(record, type(error).__name__)

    def _format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, IST).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": _render(record),
        }
        for key, value in vars(record).items():
            if (key in _STANDARD or key.startswith("_") or key in out or key.lower() in CONTENT_FIELDS
                    or _CONTENT_PARTS.search(key)):
                continue
            out[key] = _field(key, value)
        if record.exc_info and record.exc_info[0] is not None:
            exc_type, _exc, tb = record.exc_info
            out["exc_type"] = exc_type.__name__
            out["exc_frames"] = [redact(f"{os.path.basename(f.filename)}:{f.lineno}:{f.name}")
                                 for f in traceback.extract_tb(tb)]
        return json.dumps(out, ensure_ascii=False, default=lambda _v: WITHHELD)


def _withheld_line(record: logging.LogRecord | None, error: str) -> str:
    """A line that carries only time, level, logger, ``[withheld]`` and the error type."""
    try:
        ts = datetime.fromtimestamp(record.created, IST).isoformat(timespec="milliseconds")
        level, name = str(record.levelname), str(record.name)
    except Exception:  # noqa: BLE001
        ts, level, name = datetime.now(IST).isoformat(timespec="milliseconds"), "ERROR", "renewals.logsetup"
    return json.dumps({"ts": ts, "level": level, "logger": name, "msg": WITHHELD, "log_error": error})


class SafeStreamHandler(logging.StreamHandler):
    """A stream handler whose error path never prints the record.

    ``logging.Handler.handleError`` writes the template and the raw arguments to stderr when a write fails; owner
    words are passed as arguments, so that fallback would leak them. Here a failure writes one withheld line to stderr
    at most, and is otherwise swallowed.
    """

    def handleError(self, record: logging.LogRecord) -> None:  # noqa: N802
        error = sys.exc_info()[0]
        try:
            if sys.stderr is not None and sys.stderr is not self.stream:
                sys.stderr.write(_withheld_line(record, error.__name__ if error else "Error") + "\n")
        except Exception:  # noqa: BLE001
            pass


_UVICORN = ("uvicorn", "uvicorn.error", "uvicorn.access")


def configure(stream: IO[str] | None = None, level: int = logging.INFO) -> None:
    """Send every log record (the app's and uvicorn's) through one JSON handler."""
    handler = SafeStreamHandler(stream or sys.stderr)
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
