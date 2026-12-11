"""Keyed hashing for mobile numbers so a raw number never has to be stored twice."""
from __future__ import annotations

import hashlib
import hmac


def normalize_mobile(mobile: str) -> str:
    return "".join(ch for ch in mobile if ch.isdigit() or ch == "+")


def hash_mobile(mobile: str, pepper: str) -> str:
    if not pepper:
        raise ValueError("pepper is required")
    return hmac.new(pepper.encode("utf-8"), normalize_mobile(mobile).encode("utf-8"), hashlib.sha256).hexdigest()


def mask_mobile(mobile: str) -> str:
    digits = normalize_mobile(mobile)
    if len(digits) <= 7:
        return "*" * len(digits)
    return digits[:3] + "****" + digits[-4:]
