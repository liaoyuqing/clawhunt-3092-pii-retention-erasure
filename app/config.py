"""Runtime configuration. Secrets come from environment variables only."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


class ConfigError(RuntimeError):
    """Raised when a required environment variable is missing."""


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"environment variable {name} is required")
    return value


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    database_url: str
    search_path: str | None
    pii_hash_pepper: str
    site_admin_token: str
    scheduler_enabled: bool
    scheduler_hour: int
    scheduler_minute: int
    retention_synced_days: int
    retention_months: int
    object_storage_backend: str
    member_signed_mobile_hashes: frozenset[str]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    hashes = os.environ.get("MEMBER_SIGNED_MOBILE_HASHES", "")
    return Settings(
        database_url=_require("DATABASE_URL"),
        search_path=(os.environ.get("APP_DB_SEARCH_PATH") or "").strip() or None,
        pii_hash_pepper=_require("PII_HASH_PEPPER"),
        site_admin_token=os.environ.get("SITE_ADMIN_TOKEN", "").strip(),
        scheduler_enabled=_env_bool("PII_PURGE_SCHEDULER_ENABLED", False),
        scheduler_hour=int(os.environ.get("PII_PURGE_HOUR", "3")),
        scheduler_minute=int(os.environ.get("PII_PURGE_MINUTE", "30")),
        retention_synced_days=int(os.environ.get("PII_RETENTION_SYNCED_DAYS", "30")),
        retention_months=int(os.environ.get("PII_RETENTION_MONTHS", "12")),
        object_storage_backend=(os.environ.get("OBJECT_STORAGE_BACKEND") or "mock").strip().lower(),
        member_signed_mobile_hashes=frozenset(h.strip() for h in hashes.split(",") if h.strip()),
    )
