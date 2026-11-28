"""Deterministic hold-out assignment: a hash of the renewal id and a salt, never anyone's choice."""

from __future__ import annotations

import hashlib

_BUCKETS = 10_000


def bucket(renewal_id: str | int, salt: str) -> int:
    """A stable number from 0 to 9999 for this renewal."""
    digest = hashlib.sha256(f"{salt}:{renewal_id}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % _BUCKETS


def is_holdout(renewal_id: str | int, share: float, salt: str) -> bool:
    """True when this renewal is in the hold-out group (gets today's process)."""
    return bucket(renewal_id, salt) < round(share * _BUCKETS)


def group(renewal_id: str | int, share: float, salt: str) -> str:
    return "holdout" if is_holdout(renewal_id, share, salt) else "treated"
