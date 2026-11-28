"""RR-101 review finding: a token is read (to find its row) before its signature is checked, so a crafted,
unsigned token with an odd STRUCTURE must be refused as not valid, never a server error.

A deeply nested payload made ``json.loads`` raise RecursionError (HTTP 500 on the open pay and document
routes; main answered 400/403). Tokens are now refused by length before they are decoded, and a payload
that still cannot be read is not valid.
"""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from app import security


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


DEEP = _b64(b"[" * 5000) + ".AAAA"                  # the reviewer's repro: depth 5000
SHALLOW_DEEP = _b64(b"[" * 1100) + ".AAAA"          # about 1.5 KB is enough on its own
# How deep json.loads may go before RecursionError depends on the Python build; these two raise on 3.13 here.
CLOSED_DEEPER = _b64(b"[" * 20000 + b"]" * 20000) + ".AAAA"
UNCLOSED_DEEPER = _b64(b"[" * 100000) + ".AAAA"
LONG = _b64(b'{"payment_id":1,"pad":"' + b"x" * 4000 + b'"}') + "." + "A" * 43


@pytest.fixture
def lenient(app):
    """A client that turns a server error into a 500 response instead of raising it."""
    with TestClient(app, raise_server_exceptions=False, follow_redirects=False) as client:
        yield client


@pytest.mark.parametrize(
    "token", [DEEP, SHALLOW_DEEP, CLOSED_DEEPER, LONG],
    ids=["depth 5000", "depth 1100", "closed depth 20000", "4 KB payload"],
)  # UNCLOSED_DEEPER (133 KB) is longer than the test client lets a URL be; peek_token is tested with it below
def test_an_oddly_built_token_is_not_valid_on_every_open_route(lenient, token) -> None:
    assert lenient.get(f"/pay/{token}").status_code == 400
    assert lenient.post(f"/pay/{token}/submit", data={"outcome": "paid"}).status_code == 400
    assert lenient.get("/api/policies/1/pdf", params={"t": token}).status_code == 403


@pytest.mark.parametrize("token", [DEEP, SHALLOW_DEEP, CLOSED_DEEPER, UNCLOSED_DEEPER, LONG, "", ".", "a.b.c", "%%%.AAAA"])
def test_peek_token_never_raises(token) -> None:
    assert security.peek_token(token) is None


def test_a_real_link_is_well_inside_the_length_cap() -> None:
    link = security.sign_token({"policy_id": security.MAX_ROW_ID, "scope": "policy_pdf"}, 10 * 365 * 24 * 3600)
    assert len(link) < security.MAX_TOKEN_LENGTH // 2
