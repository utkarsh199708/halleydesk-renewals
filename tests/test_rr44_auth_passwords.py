"""RR-22 (T-44) console sign-in: the password hash (salted scrypt from the standard library).

Named test_rr44_* so it never collides with the RR-22 structured-claims tests (test_rr22_*).
"""

from __future__ import annotations

import pytest

from app.auth import passwords


def test_a_hash_is_salted_scrypt_and_never_holds_the_password() -> None:
    stored = passwords.hash_password("correct horse battery")
    again = passwords.hash_password("correct horse battery")
    assert stored.startswith("scrypt$")
    assert stored != again  # a fresh salt each time
    assert "correct horse battery" not in stored
    algorithm, n, r, p, salt, digest = stored.split("$")
    assert algorithm == "scrypt" and int(n) >= 2**14 and int(r) >= 8 and int(p) >= 1
    assert salt and digest


def test_the_right_password_verifies_and_a_wrong_one_does_not() -> None:
    stored = passwords.hash_password("correct horse battery")
    assert passwords.verify_password("correct horse battery", stored) is True
    assert passwords.verify_password("correct horse batterY", stored) is False
    assert passwords.verify_password("", stored) is False


@pytest.mark.parametrize(
    "stored",
    ["", "plain-text", "scrypt$16384$8$1$AAAA", "md5$x$y", "scrypt$9999999999$8$1$AAAA$BBBB", "scrypt$a$b$c$d$e"],
)
def test_a_broken_or_hostile_stored_hash_never_verifies(stored: str) -> None:
    assert passwords.verify_password("anything at all", stored) is False


def test_a_tampered_digest_does_not_verify() -> None:
    stored = passwords.hash_password("correct horse battery")
    head, digest = stored.rsplit("$", 1)
    flipped = ("A" if digest[0] != "A" else "B") + digest[1:]
    assert passwords.verify_password("correct horse battery", f"{head}${flipped}") is False


@pytest.mark.parametrize("weak", ["short", "", "x" * 11, "y" * 300])
def test_a_password_that_is_too_short_or_too_long_is_refused(weak: str) -> None:
    with pytest.raises(passwords.PasswordRejected):
        passwords.check_strength(weak)


def test_a_long_enough_password_is_accepted() -> None:
    passwords.check_strength("twelve chars")
