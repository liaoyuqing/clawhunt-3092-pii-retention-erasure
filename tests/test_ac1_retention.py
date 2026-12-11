"""AC1: the daily task anonymises applications once their retention window has passed."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select, text

from app.models import SiteApplication, SiteAppointment, SitePiiPurgeLog
from app.pii.retention import ADVISORY_LOCK_KEY
from tests.conftest import NOW


def _log_count(session) -> int:
    return int(session.execute(select(func.count()).select_from(SitePiiPurgeLog)).scalar_one())


def test_synced_31_days_application_is_anonymized_and_number_kept(session, purge, make_application):
    row = make_application(
        lead_sync_status="synced",
        synced_to_lead_at=NOW - timedelta(days=31),
        contact_name="王五",
        mobile="13812345678",
    )
    original_no = row.application_no
    original_hash = row.mobile_hash
    original_industry = row.industry_direction
    original_source = row.source
    original_submitted = row.submitted_at

    report = purge()

    session.expire_all()
    row = session.get(SiteApplication, row.id)
    assert report["applications"] == 1
    assert report["attachments"] == 0
    assert report["reasons"] == {"retention_30d_synced": 1}
    assert row.contact_name == "已匿名"
    assert row.mobile is None
    assert row.wechat_id is None
    assert row.mobile_hash != original_hash
    assert len(row.mobile_hash) == 64
    assert row.application_no == original_no
    assert row.industry_direction == original_industry
    assert row.source == original_source
    assert row.submitted_at == original_submitted
    assert row.anonymized_at is not None
    assert _log_count(session) == 1


def test_synced_29_days_application_is_untouched(session, purge, make_application):
    row = make_application(synced_to_lead_at=NOW - timedelta(days=29))
    report = purge()
    session.expire_all()
    row = session.get(SiteApplication, row.id)
    assert report["applications"] == 0
    assert row.contact_name == "张三"
    assert row.mobile is not None
    assert row.anonymized_at is None
    assert _log_count(session) == 0


def test_failed_sync_13_months_application_is_purged(session, purge, make_application):
    row = make_application(
        lead_sync_status="failed",
        synced_to_lead_at=None,
        submitted_at=NOW - timedelta(days=400),
    )
    report = purge()
    session.expire_all()
    row = session.get(SiteApplication, row.id)
    assert report["applications"] == 1
    assert report["reasons"] == {"retention_12m_unsynced": 1}
    assert row.contact_name == "已匿名"
    assert row.anonymized_at is not None


def test_failed_sync_11_months_application_is_untouched(session, purge, make_application):
    row = make_application(
        lead_sync_status="failed",
        synced_to_lead_at=None,
        submitted_at=NOW - timedelta(days=330),
    )
    report = purge()
    session.expire_all()
    row = session.get(SiteApplication, row.id)
    assert report["applications"] == 0
    assert row.contact_name == "张三"


def test_duplicate_application_older_than_12_months_is_purged(session, purge, make_application):
    row = make_application(
        lead_sync_status="duplicate",
        synced_to_lead_at=None,
        submitted_at=NOW - timedelta(days=400),
    )
    report = purge()
    session.expire_all()
    row = session.get(SiteApplication, row.id)
    assert report["reasons"] == {"retention_12m_duplicate": 1}
    assert row.mobile is None


def test_never_synced_application_older_than_12_months_is_purged(session, purge, make_application):
    row = make_application(
        lead_sync_status="not_synced",
        synced_to_lead_at=None,
        submitted_at=NOW - timedelta(days=400),
    )
    report = purge()
    session.expire_all()
    assert report["reasons"] == {"retention_12m_unsynced": 1}
    assert session.get(SiteApplication, row.id).contact_name == "已匿名"


def test_second_run_writes_no_duplicate_purge_log(session, purge, make_application):
    make_application(synced_to_lead_at=NOW - timedelta(days=40))
    first = purge()
    second = purge()
    assert first["applications"] == 1
    assert second["applications"] == 0
    assert _log_count(session) == 1


def test_appointment_older_than_12_months_is_purged(session, purge, make_appointment):
    row = make_appointment(visit_at=NOW - timedelta(days=400))
    report = purge()
    session.expire_all()
    row = session.get(SiteAppointment, row.id)
    assert report["appointments"] == 1
    assert report["reasons"] == {"retention_12m_appointment": 1}
    assert row.visitor_name == "已匿名"
    assert row.mobile is None
    assert row.wechat_id is None
    assert row.appointment_no.startswith("APT")


def test_appointment_within_12_months_is_untouched(session, purge, make_appointment):
    row = make_appointment(visit_at=NOW - timedelta(days=330))
    report = purge()
    session.expire_all()
    assert report["appointments"] == 0
    assert session.get(SiteAppointment, row.id).visitor_name == "李四"


def test_concurrent_run_is_skipped_by_advisory_lock(engine, session, purge, make_application):
    make_application(synced_to_lead_at=NOW - timedelta(days=31))
    with engine.connect() as conn:
        conn.execute(text("select pg_advisory_lock(:key)"), {"key": ADVISORY_LOCK_KEY})
        try:
            report = purge()
        finally:
            conn.execute(text("select pg_advisory_unlock(:key)"), {"key": ADVISORY_LOCK_KEY})
    assert report["skipped_locked"] is True
    assert report["applications"] == 0
    assert _log_count(session) == 0
