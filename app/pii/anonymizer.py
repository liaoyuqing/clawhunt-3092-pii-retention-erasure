"""The single anonymisation function used by both retention and erasure handling."""
from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SiteApplication, SiteAppointment, SiteAttachment, SitePiiPurgeLog
from app.pii.storage import ObjectStorage

ANONYMIZED_NAME = "已匿名"

SUBJECT_MODELS = {"application": SiteApplication, "appointment": SiteAppointment}
NAME_FIELDS = {"application": "contact_name", "appointment": "visitor_name"}
NUMBER_FIELDS = {"application": "application_no", "appointment": "appointment_no"}

REASON_RETENTION_SYNCED = "retention_30d_synced"
REASON_RETENTION_UNSYNCED = "retention_12m_unsynced"
REASON_RETENTION_DUPLICATE = "retention_12m_duplicate"
REASON_RETENTION_APPOINTMENT = "retention_12m_appointment"
REASON_ERASURE = "erasure_request"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SubjectNotFound(LookupError):
    """The referenced site-side subject does not exist."""


@dataclass(frozen=True)
class PurgeOutcome:
    subject_type: str
    subject_id: uuid.UUID
    subject_no: str
    fields: tuple[str, ...]
    attachment_keys: tuple[str, ...]
    already_anonymized: bool


def _delete_attachments(session: Session, storage: ObjectStorage, application_id: uuid.UUID, now: datetime) -> list[str]:
    rows = session.scalars(
        select(SiteAttachment)
        .where(SiteAttachment.application_id == application_id, SiteAttachment.deleted_at.is_(None))
        .order_by(SiteAttachment.object_key)
    ).all()
    keys: list[str] = []
    for row in rows:
        storage.delete(row.object_key)
        row.deleted_at = now
        keys.append(row.object_key)
    return keys


def anonymize_subject(
    session: Session,
    storage: ObjectStorage,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    reason: str,
    erasure_request_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> PurgeOutcome:
    """Replace the direct identifiers of one site application or appointment.

    Kept identifiers: application_no / appointment_no, industry_direction, source and all
    timestamps. Names become the literal placeholder, mobile and wechat_id become NULL,
    mobile_hash is rotated to a random value and attachments are removed from object
    storage. Exactly one site_pii_purge_log row is written and its fields list is computed
    from the values that really changed, so the audit row can never over- or under-report.
    """
    model = SUBJECT_MODELS.get(subject_type)
    if model is None:
        raise ValueError(f"unknown subject_type: {subject_type}")
    row = session.get(model, subject_id, with_for_update=True)
    if row is None:
        raise SubjectNotFound(f"{subject_type} {subject_id} not found")
    number = getattr(row, NUMBER_FIELDS[subject_type])
    if row.anonymized_at is not None:
        return PurgeOutcome(subject_type, subject_id, number, (), (), True)

    name_field = NAME_FIELDS[subject_type]
    tracked = (name_field, "mobile", "wechat_id", "mobile_hash")
    before = {field: getattr(row, field) for field in tracked}

    ts = now or utcnow()
    setattr(row, name_field, ANONYMIZED_NAME)
    row.mobile = None
    row.wechat_id = None
    row.mobile_hash = secrets.token_hex(32)
    row.anonymized_at = ts
    row.updated_at = ts

    attachment_keys: list[str] = []
    if subject_type == "application":
        attachment_keys = _delete_attachments(session, storage, row.id, ts)

    after = {field: getattr(row, field) for field in tracked}
    changed = [field for field in tracked if before[field] != after[field]]
    if attachment_keys:
        # Only the logical field name is audited; object keys stay out of the log so a log
        # reader cannot recover the storage path of a deleted attachment.
        changed.append("attachments")

    log = SitePiiPurgeLog(
        org_id=row.org_id,
        site_id=row.site_id,
        subject_type=subject_type,
        subject_id=subject_id,
        subject_no=number,
        fields=changed,
        reason=reason,
        erasure_request_id=erasure_request_id,
        purged_at=ts,
    )
    session.add(log)
    session.flush()
    return PurgeOutcome(subject_type, subject_id, number, tuple(changed), tuple(attachment_keys), False)
