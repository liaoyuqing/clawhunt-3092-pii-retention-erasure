"""S2-MDM stub: tells the site whether a mobile belongs to a signed member."""
from __future__ import annotations

from typing import Protocol

from app.config import get_settings


class MemberDirectory(Protocol):
    def is_signed_member(self, mobile_hash: str) -> bool: ...


class MockMemberDirectory:
    """Hash-only membership lookup used until the member data centre integration lands.

    The integration point is GET /api/v1/mdm/members/lookup?mobile_hash=... . Until then the
    set comes from MEMBER_SIGNED_MOBILE_HASHES, so no member mobile number is ever stored.
    """

    def __init__(self, signed_mobile_hashes: set[str] | frozenset[str] | None = None) -> None:
        self._hashes = set(signed_mobile_hashes or ())

    def is_signed_member(self, mobile_hash: str) -> bool:
        return mobile_hash in self._hashes


_directory: MemberDirectory | None = None


def get_member_directory() -> MemberDirectory:
    global _directory
    if _directory is None:
        _directory = MockMemberDirectory(get_settings().member_signed_mobile_hashes)
    return _directory


def set_member_directory(directory: MemberDirectory) -> None:
    global _directory
    _directory = directory
