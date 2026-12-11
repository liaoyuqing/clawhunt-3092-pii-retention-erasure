"""Schema and scheduling checks: two new tables from one migration, one daily cron job."""
from __future__ import annotations

from sqlalchemy import text

from app.config import get_settings
from app.tasks import JOB_ID, build_scheduler


def test_two_new_privacy_tables_exist(schema, session):
    tables = set(
        session.execute(
            text(
                "select table_name from information_schema.tables "
                "where table_schema = :schema and table_type = 'BASE TABLE'"
            ),
            {"schema": schema},
        ).scalars()
    )
    assert {
        "site_application",
        "site_appointment",
        "site_attachment",
        "site_pii_purge_log",
        "site_privacy_erasure_request",
    } <= tables


def test_purge_log_and_erasure_columns(schema, session):
    def columns(table: str) -> set[str]:
        return set(
            session.execute(
                text(
                    "select column_name from information_schema.columns "
                    "where table_schema = :schema and table_name = :table"
                ),
                {"schema": schema, "table": table},
            ).scalars()
        )

    log_columns = columns("site_pii_purge_log")
    assert {"subject_type", "subject_id", "subject_no", "fields", "reason", "purged_at"} <= log_columns
    erasure_columns = columns("site_privacy_erasure_request")
    assert {"request_no", "status", "mobile_masked", "mobile_hash", "sms_verified_at"} <= erasure_columns

    version = session.execute(text("select version_num from alembic_version")).scalar_one()
    assert version == "0002_pii_tables"


def test_scheduler_registers_one_daily_job():
    scheduler = build_scheduler(get_settings())
    job = scheduler.get_job(JOB_ID)
    assert job is not None
    trigger = str(job.trigger)
    assert "cron" in trigger
    assert "hour='3'" in trigger
    assert "minute='30'" in trigger
    assert scheduler.get_jobs() and len(scheduler.get_jobs()) == 1
