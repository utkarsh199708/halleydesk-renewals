"""Password hashes: salted scrypt from the standard library (``hashlib.scrypt``).

Stored form: ``scrypt$<n>$<r>$<p>$<salt, base64url>$<hash, base64url>``. A fresh 16-byte salt for every
hash. ``verify_password`` reads the cost from the stored text but refuses a cost outside sane bounds, so
a planted row cannot make the server spend minutes on one sign-in.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SALT_BYTES = 16
HASH_BYTES = 32
MIN_LENGTH = 12
MAX_LENGTH = 256
_MAXMEM = 64 * 1024 * 1024


class PasswordRejected(ValueError):
    """The password is not acceptable (too short or too long). The message never repeats it."""


def check_strength(password: str) -> None:
    """Refuse a password shorter than 12 or longer than 256 characters."""
    if not isinstance(password, str) or len(password) < MIN_LENGTH:
        raise PasswordRejected(f"A password needs at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        raise PasswordRejected(f"A password can have at most {MAX_LENGTH} characters.")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text.encode("ascii") + b"=" * (-len(text) % 4))


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=HASH_BYTES)


def hash_password(password: str) -> str:
    """The stored form of a password. Call ``check_strength`` first for a new password."""
    salt = secrets.token_bytes(SALT_BYTES)
    digest = _derive(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    """True when ``password`` matches ``stored``. Constant-time compare; False for anything malformed."""
    if not isinstance(password, str) or not isinstance(stored, str) or len(password) > MAX_LENGTH:
        return False
    parts = stored.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt, expected = _unb64(parts[4]), _unb64(parts[5])
    except (ValueError, UnicodeError):
        return False
    if not (2**10 <= n <= 2**17 and n & (n - 1) == 0 and 1 <= r <= 16 and 1 <= p <= 4):
        return False
    if len(salt) < 8 or len(expected) != HASH_BYTES:
        return False
    try:
        actual = _derive(password, salt, n, r, p)
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(actual, expected)


_DUMMY = hash_password("not-a-real-password-only-for-timing")


def spend_like_a_check(password: str) -> None:
    """Do the work of one check, so an unknown name answers in the same time as a wrong password."""
    verify_password(password if isinstance(password, str) else "", _DUMMY)
