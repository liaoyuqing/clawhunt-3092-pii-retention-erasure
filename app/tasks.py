"""Daily retention job and its scheduler wiring."""
from __future__ import annotations

import logging
from datetime import datetime

from app.config import Settings, get_settings
from app.db import get_session_factory
from app.pii.retention import run_retention_purge
from app.pii.storage import get_storage

logger = logging.getLogger("app.tasks")

JOB_ID = "site-pii-daily-purge"


def run_daily_purge(now: datetime | None = None, settings: Settings | None = None) -> dict:
    """Entry point of the daily task: one transaction, idempotent, machine readable report."""
    settings = settings or get_settings()
    storage = get_storage()
    session = get_session_factory()()
    try:
        report = run_retention_purge(session, storage, now=now, settings=settings)
    finally:
        session.close()
    logger.info("site pii purge finished", extra={"report": report})
    return report


def build_scheduler(settings: Settings | None = None):
    from apscheduler.schedulers.background import BackgroundScheduler

    settings = settings or get_settings()
    scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
    scheduler.add_job(
        run_daily_purge,
        trigger="cron",
        hour=settings.scheduler_hour,
        minute=settings.scheduler_minute,
        id=JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    return scheduler


def start_scheduler(settings: Settings | None = None):
    scheduler = build_scheduler(settings)
    scheduler.start()
    logger.info("site pii purge scheduler started, job=%s", JOB_ID)
    return scheduler
