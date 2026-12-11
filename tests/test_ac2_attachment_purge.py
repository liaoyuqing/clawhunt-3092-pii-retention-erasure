"""AC2: attachments of an anonymised application are removed from object storage."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.models import SiteAttachment, SitePiiPurgeLog
from tests.conftest import NOW


def test_attachments_are_deleted_from_object_storage(session, storage, purge, make_application, make_attachment):
    row = make_application(synced_to_lead_at=NOW - timedelta(days=31))
    first = make_attachment(row)
    second = make_attachment(row)
    keys = sorted([first.object_key, second.object_key])
    assert storage.list_keys() == keys

    report = purge()

    assert report["applications"] == 1
    assert report["attachments"] == 2
    assert storage.list_keys() == []
    assert storage.exists(first.object_key) is False
    assert storage.exists(second.object_key) is False
    assert sorted(storage.delete_calls) == keys
    session.expire_all()
    rows = session.scalars(select(SiteAttachment)).all()
    assert len(rows) == 2
    assert all(item.deleted_at is not None for item in rows)
    log = session.scalars(select(SitePiiPurgeLog)).one()
    assert "attachment_keys" in log.fields


def test_attachment_of_a_subject_within_retention_is_kept(session, storage, purge, make_application, make_attachment):
    row = make_application(synced_to_lead_at=NOW - timedelta(days=10))
    attachment = make_attachment(row)

    report = purge()

    assert report["applications"] == 0
    assert storage.exists(attachment.object_key) is True
    assert storage.delete_calls == []
    session.expire_all()
    session.get(SiteAttachment, attachment.id).deleted_at is None
