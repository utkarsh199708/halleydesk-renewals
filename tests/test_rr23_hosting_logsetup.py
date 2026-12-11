"""RR-23 (T-45) structured JSON logs: off by default, and never carry message text, owner phone numbers or secrets.

Every planted value below is synthetic. Key-shaped strings are built at run time so no key-shaped text sits in the file.
"""

from __future__ import annotations

import gc
import io
import json
import logging

import pytest

from app import logsetup

OWNER_TEXT = "Mera renewal kitna hai, please call me back tonight"
OWNER_PHONE = "+910000000117"
BARE_PHONE = "0000000117"
FAKE_KEY = "sk-" + "ant-" + "planted0FAKE0value0for0tests0only"
FAKE_AWS = "AKIA" + "PLANTEDFAKEVALUE"
FAKE_SECRET = "planted-signing-secret-value-for-tests-0001"
FAKE_CODE = "planted-access-code-0002"


@pytest.fixture
def capture(monkeypatch: pytest.MonkeyPatch):
    """Turn JSON logs on, plant secrets in the environment, and return (logger, buffer)."""
    monkeypatch.setenv("RENEWALS_JSON_LOGS", "1")
    monkeypatch.setenv("RENEWALS_SECRET", FAKE_SECRET)
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", FAKE_CODE)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    buf = io.StringIO()
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    assert logsetup.configure_from_env(stream=buf) is True
    yield logging.getLogger("renewals.test"), buf
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])


def _lines(buf: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]


def _assert_clean(output: str) -> None:
    for planted in (OWNER_TEXT, "kitna hai", OWNER_PHONE, BARE_PHONE, "0000000117", FAKE_KEY, "planted0FAKE", FAKE_AWS,
                    FAKE_SECRET, FAKE_CODE):
        assert planted not in output, f"planted value leaked into the log: {planted!r}"


def test_json_logs_are_off_by_default(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("RENEWALS_JSON_LOGS", raising=False)
    root = logging.getLogger()
    before = root.handlers[:]
    assert logsetup.enabled() is False
    assert logsetup.configure_from_env(stream=io.StringIO()) is False
    assert root.handlers == before


@pytest.mark.parametrize("value, expected", [("", False), ("0", False), ("off", False), ("false", False),
                                             ("1", True), ("on", True), ("true", True), ("JSON", True)])
def test_the_switch_reads_common_words(monkeypatch: pytest.MonkeyPatch, value: str, expected: bool):
    monkeypatch.setenv("RENEWALS_JSON_LOGS", value)
    assert logsetup.enabled() is expected


def test_each_line_is_one_json_object_with_the_standard_fields(capture):
    log, buf = capture
    log.info("renewal %s moved to %s", "RN-0001", "reminded", extra={"renewal_id": "RN-0001", "event": "state"})
    [line] = _lines(buf)
    assert line["level"] == "INFO"
    assert line["logger"] == "renewals.test"
    assert line["msg"] == "renewal RN-0001 moved to reminded"
    assert line["renewal_id"] == "RN-0001" and line["event"] == "state"
    assert line["ts"].endswith("+05:30")


def test_owner_text_passed_as_an_argument_is_withheld(capture):
    log, buf = capture
    log.info("inbound message: %s", OWNER_TEXT)
    log.warning("reply was %r", OWNER_TEXT)
    out = buf.getvalue()
    _assert_clean(out)
    assert out.count(logsetup.WITHHELD) == 2


def test_owner_text_in_extra_fields_is_dropped(capture):
    log, buf = capture
    log.info("turn done", extra={"text": OWNER_TEXT, "body": OWNER_TEXT, "message_text": OWNER_TEXT,
                                 "reply": OWNER_TEXT, "note": OWNER_TEXT, "renewal_id": "RN-0002"})
    [line] = _lines(buf)
    _assert_clean(json.dumps(line))
    assert line["renewal_id"] == "RN-0002"
    assert "text" not in line and "body" not in line and "reply" not in line


def test_phone_numbers_are_masked_wherever_they_appear(capture):
    log, buf = capture
    log.info("sent to %s", OWNER_PHONE)
    log.info("owner +91 00000 00117 replied")
    log.info("bare %s", BARE_PHONE)
    log.info("ok", extra={"mobile": OWNER_PHONE, "to": OWNER_PHONE})
    out = buf.getvalue()
    _assert_clean(out)
    assert logsetup.PHONE_MASK in out


def test_keys_and_secrets_are_masked(capture):
    log, buf = capture
    log.info("key %s", FAKE_KEY)
    log.info("aws %s", FAKE_AWS)
    log.info("header Authorization: Bearer %s", FAKE_CODE)
    log.info("secret is " + FAKE_SECRET)
    log.info("code=%s", FAKE_CODE, extra={"token": FAKE_SECRET, "api_key": FAKE_KEY})
    log.info("-----BEGIN " + "PRIVATE KEY-----MIIplanted")
    _assert_clean(buf.getvalue())


def test_an_exception_keeps_its_type_and_place_but_not_its_message(capture):
    log, buf = capture
    try:
        raise ValueError(f"could not parse {OWNER_TEXT} from {OWNER_PHONE} with {FAKE_KEY}")
    except ValueError:
        log.exception("turn failed")
    [line] = _lines(buf)
    _assert_clean(json.dumps(line))
    assert line["exc_type"] == "ValueError"
    assert any("test_rr23_hosting_logsetup.py" in frame for frame in line["exc_frames"])


def test_safe_identifiers_and_numbers_pass(capture):
    log, buf = capture
    log.info("renewal %s attempt %d of %d took %.1f s ok=%s", "RN-0003", 2, 5, 1.25, True)
    [line] = _lines(buf)
    assert line["msg"] == "renewal RN-0003 attempt 2 of 5 took 1.2 s ok=True"


def test_the_redact_helper_is_usable_on_its_own(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RENEWALS_SECRET", FAKE_SECRET)
    cleaned = logsetup.redact(f"{OWNER_PHONE} {FAKE_KEY} {FAKE_SECRET} {BARE_PHONE}")
    _assert_clean(cleaned)


def test_uvicorn_loggers_are_routed_through_the_same_formatter(capture):
    _log, buf = capture
    logging.getLogger("uvicorn.error").info("started for %s", OWNER_PHONE)
    [line] = _lines(buf)
    assert line["logger"] == "uvicorn.error"
    _assert_clean(json.dumps(line))


# ------------------------------------------------------------------------------------------- gate round 1 (RR-23)

@pytest.mark.parametrize("call", [
    lambda log: log.info("sent to %s", "00000-00117"),
    lambda log: log.info("sent to %s", "00000.00117"),
    lambda log: log.info("x", extra={"ref": "00000-00117"}),  # a field name that is neither phone- nor content-like
    lambda log: log.info("owner 00000 00117 replied"),
    lambda log: log.info("owner (+91) 00000 00117"),
    lambda log: log.info("owner 91 00000 00117"),
    lambda log: log.info("owner 0 00000-00117"),
    lambda log: log.info("owner (00000) 00117"),
])
def test_phone_numbers_split_by_spaces_hyphens_dots_or_brackets_are_masked(capture, call):
    log, buf = capture
    call(log)
    out = buf.getvalue()
    assert "00117" not in out and "00000" not in out, out
    assert logsetup.PHONE_MASK in out


def test_dates_times_and_counts_are_not_mistaken_for_phones(capture):
    log, buf = capture
    log.info("due %s at %s, %d of %d, took %.2f s", "2026-11-25", "10:00", 3, 5, 1.25)
    assert json.loads(buf.getvalue())["msg"] == "due 2026-11-25 at 10:00, 3 of 5, took 1.25 s"


@pytest.mark.parametrize("value", ["Nahi", "Haan", "Rohan", "owner@mail.example.com", "a.b@example.com"])
def test_one_word_replies_names_and_emails_are_withheld(capture, value):
    log, buf = capture
    log.info("got %s", value)
    log.info("x", extra={"owner_message": value, "customer_name": value, "state": value})
    out = buf.getvalue()
    assert value not in out, out


def test_a_non_string_log_message_is_withheld(capture):
    log, buf = capture
    log.info({"text": OWNER_TEXT, "phone": OWNER_PHONE})
    [line] = _lines(buf)
    assert line["msg"] == logsetup.WITHHELD


def test_credentials_in_connection_strings_are_masked(capture, monkeypatch: pytest.MonkeyPatch):
    log, buf = capture
    dsn = "postgres://renewals:planted-db-pw-0003@db.example.com/renewals"
    monkeypatch.setenv("RENEWALS_DATABASE_URL", "postgres://renewals:planted-db-pw-0004@db.example.com/r")
    log.info("connecting to %s", dsn)
    log.info("db is " + dsn)
    log.info("env db is " + "postgres://renewals:planted-db-pw-0004@db.example.com/r")
    out = buf.getvalue()
    assert "planted-db-pw" not in out, out


def test_an_extra_field_named_for_the_owner_is_dropped_whole(capture):
    log, buf = capture
    log.info("x", extra={"owner": "00000-00117", "owner_message": "haan", "renewal_id": "RN-0004"})
    [line] = _lines(buf)
    assert "owner" not in line and "owner_message" not in line and line["renewal_id"] == "RN-0004"


# ------------------------------------------------------------------------------------------- gate round 2 (RR-23)

import time  # noqa: E402

LONG_INPUTS = [
    "1" * 64 + "a",
    ("1" * 30 + "a ") * 20,
    "20261128103000123456789Z",
    "27182818284590452353602874713527abcdef",
    "1 " * 5000 + "a",
    "1-" * 5000 + "a",
    "(1)" * 3000 + "a",
    "+91" + " " * 5000 + "a",
    "postgres://" + "u" * 5000,
    "ey" + "a" * 20000,
]


@pytest.mark.parametrize("text", LONG_INPUTS, ids=range(len(LONG_INPUTS)))
def test_redact_takes_linear_time_on_long_digit_runs(text):
    # Best of a few calls with the garbage collector paused: one un-warmed call late in a long CI run can overshoot on a
    # busy runner. A quadratic pattern still takes seconds on these inputs, so the 0.1 s limit keeps its meaning.
    gc_was_on = gc.isenabled()
    gc.disable()
    try:
        best = float("inf")
        for _ in range(5):
            started = time.perf_counter()
            logsetup.redact(text)
            best = min(best, time.perf_counter() - started)
    finally:
        if gc_was_on:
            gc.enable()
    assert best < 0.1


def test_a_long_id_through_the_logger_is_fast(capture):
    log, buf = capture
    started = time.perf_counter()
    log.info("job %s", "27182818284590452353602874713527abcdef")
    log.info("x", extra={"ref": "1" * 64 + "a"})
    log.info("template " + "1" * 64 + "a")
    assert time.perf_counter() - started < 0.2


@pytest.mark.parametrize("template", [
    "owner 00000 - 00117 replied",
    "owner 00000–00117 replied",
    "owner 00000/00117 replied",
    "owner 00000_00117 replied",
    "owner 0 0 0 0 0 0 0 1 1 7 replied",
    "owner +91-00000-00117",
])
def test_more_split_phone_shapes_in_the_template_are_masked(capture, template):
    log, buf = capture
    log.info(template)
    out = buf.getvalue()
    assert "00117" not in out and "1 1 7" not in out, out
    assert logsetup.PHONE_MASK in out


def test_a_password_with_an_unencoded_at_sign_is_masked_whole(capture):
    log, buf = capture
    log.info("db postgresql://user:planted-p@ss-0005@db.example.com/r")
    out = buf.getvalue()
    assert "planted" not in out and "ss-0005" not in out, out
    assert "db.example.com" in out


@pytest.mark.parametrize("template", ["host=db password=planted-pw-0006", "pwd=planted-pw-0006 user=x",
                                      "token = planted-pw-0006", "secret=planted-pw-0006"])
def test_key_value_secrets_in_the_template_are_masked(capture, template):
    log, buf = capture
    log.info(template)
    assert "planted-pw-0006" not in buf.getvalue()


def test_the_bare_password_of_a_credential_url_variable_is_masked(capture, monkeypatch: pytest.MonkeyPatch):
    log, buf = capture
    monkeypatch.setenv("RENEWALS_DATABASE_URL", "postgres://renewals:planted-bare-0007@db.example.com/r")
    log.info("retry with planted-bare-0007")
    assert "planted-bare-0007" not in buf.getvalue()


# ------------------------------------------------------------------------------------------- review round (RR-23)

OWNER_LINE = "Ananya Deshpande " + "+910000000118"


@pytest.mark.parametrize("call", [
    lambda log: log.info("owner %s took %d", OWNER_LINE, float("inf")),
    lambda log: log.info("owner %s code %c", OWNER_LINE, 10 ** 12),
    lambda log: log.info("owner %s", OWNER_LINE, extra={"count": 10 ** 5000}),
    lambda log: log.info("owner %(who)s took %(n)d", {"who": OWNER_LINE, "n": float("nan")}),
], ids=["inf-d", "big-c", "huge-int-extra", "nan-dict"])
def test_a_formatting_error_fails_closed(capture, capsys: pytest.CaptureFixture, call):
    """A record that cannot be formatted becomes a withheld line; nothing raw reaches the stream or stderr."""
    _root_log, buf = capture
    # Only our handler, as in the running app: pytest's own capture handler on the root would format the record itself.
    log = logging.getLogger("renewals.test.failclosed")
    log.handlers[:] = [h for h in logging.getLogger().handlers if isinstance(h.formatter, logsetup.JsonFormatter)]
    assert log.handlers
    log.propagate = False
    try:
        call(log)
    finally:
        log.handlers[:] = []
        log.propagate = True
    captured = capsys.readouterr()
    for out in (buf.getvalue(), captured.err, captured.out):
        assert "Ananya" not in out and "0000000118" not in out, out
    [line] = _lines(buf)
    assert line["level"] == "INFO" and line["logger"] == "renewals.test.failclosed"
    assert logsetup.WITHHELD in line["msg"] or line.get("log_error")


def test_the_handler_never_prints_the_record_on_a_write_error(capsys: pytest.CaptureFixture, monkeypatch):
    """A stream that fails to write must not make logging print the template and raw arguments to stderr."""
    class Broken:
        def write(self, _text):
            raise OSError("disk full")

        def flush(self):
            pass

    monkeypatch.setenv("RENEWALS_JSON_LOGS", "1")
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    try:
        logsetup.configure(Broken())
        log = logging.getLogger("renewals.test.brokenstream")
        log.handlers[:] = [h for h in root.handlers if isinstance(h.formatter, logsetup.JsonFormatter)]
        log.propagate = False
        log.info("owner %s", OWNER_LINE)
    finally:
        log.handlers[:] = []
        log.propagate = True
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])
    captured = capsys.readouterr()
    assert "Ananya" not in captured.err and "0000000118" not in captured.err, captured.err
