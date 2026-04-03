"""Utilities for generating shuffle keys used in gallery ordering."""

from __future__ import annotations

import hashlib
import secrets

_SHUFFLE_MASK = (1 << 63) - 1


def compute_shuffle_key(seed_value: str) -> int:
    """Generate a deterministic 63-bit key from an identifying string."""

    digest = hashlib.sha1(seed_value.encode("utf-8", "ignore")).hexdigest()
    raw = int(digest[:16], 16)
    masked = raw & _SHUFFLE_MASK
    if masked == 0:
        masked = (raw >> 1) & _SHUFFLE_MASK or 1
    return masked


def random_shuffle_key() -> int:
    """Return a non-zero 63-bit random key suitable for shuffle ordering."""

    while True:
        candidate = secrets.randbits(63) & _SHUFFLE_MASK
        if candidate:
            return candidate
