"""SMS verification boundary. Production plugs in the platform SMS provider."""
from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass
from typing import Protocol


class SmsVerificationFailed(Exception):
    """The submitted code did not pass verification."""


class SmsRateLimited(Exception):
    """Too many code requests for one mobile number."""


class SmsCodeService(Protocol):
    def issue(self, mobile: str, purpose: str = "erasure_request") -> "SmsChallenge": ...
    def verify(self, mobile: str, code: str, challenge_id: str | None = None) -> bool: ...


@dataclass(frozen=True)
class SmsChallenge:
    challenge_id: str
    expires_in: int
    code: str = ""  # only filled by the mock so tests can read it


class InMemorySmsCodeService:
    """Deterministic, dependency free verifier used by tests and local runs.

    Codes are single use, expire after ttl_seconds and a mobile number may only request a
    new code once per cooldown. A deployment replaces this class with the real provider
    client and keeps the same verify() contract.
    """

    def __init__(self, *, ttl_seconds: int = 300, cooldown_seconds: int = 60, max_attempts: int = 5) -> None:
        self.ttl_seconds = ttl_seconds
        self.cooldown_seconds = cooldown_seconds
        self.max_attempts = max_attempts
        self._codes: dict[str, dict] = {}
        self._last_sent: dict[str, float] = {}
        self._lock = threading.Lock()
        self._clock = time.monotonic

    def issue(self, mobile: str, purpose: str = "erasure_request") -> SmsChallenge:
        key = mobile.strip()
        now = self._clock()
        with self._lock:
            last = self._last_sent.get(key)
            if last is not None and now - last < self.cooldown_seconds:
                raise SmsRateLimited("验证码发送过于频繁，请稍后再试")
            code = f"{secrets.randbelow(1000000):06d}"
            challenge_id = secrets.token_urlsafe(12)
            self._codes[challenge_id] = {
                "mobile": key,
                "code": code,
                "expires_at": now + self.ttl_seconds,
                "attempts": 0,
                "purpose": purpose,
            }
            self._last_sent[key] = now
            return SmsChallenge(challenge_id=challenge_id, expires_in=self.ttl_seconds, code=code)

    def verify(self, mobile: str, code: str, challenge_id: str | None = None) -> bool:
        key = mobile.strip()
        now = self._clock()
        with self._lock:
            if challenge_id:
                candidates = [challenge_id]
            else:
                candidates = [cid for cid, item in self._codes.items() if item["mobile"] == key]
            for cid in candidates:
                item = self._codes.get(cid)
                if item is None or item["mobile"] != key:
                    continue
                if item["expires_at"] < now:
                    continue
                item["attempts"] += 1
                if item["attempts"] > self.max_attempts:
                    self._codes.pop(cid, None)
                    return False
                if not code or not secrets.compare_digest(item["code"], code.strip()):
                    return False
                self._codes.pop(cid, None)
                return True
            return False


_sms: SmsCodeService | None = None


def get_sms_service() -> SmsCodeService:
    global _sms
    if _sms is None:
        _sms = InMemorySmsCodeService()
    return _sms


def set_sms_service(service: SmsCodeService) -> None:
    global _sms
    _sms = service
