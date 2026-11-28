"""RR-23 (T-45) structured JSON logs: off by default, and never carry message text, owner phone numbers or secrets.

Every planted value below is synthetic. Key-shaped strings are built at run time so no key-shaped text sits in the file.
"""

from __future__ import annotations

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
