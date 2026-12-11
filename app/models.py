"""ORM models for the site-side application, appointment and privacy tables."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class SiteRowMixin:
    """Common columns required by the platform convention for business tables."""

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SiteApplication(SiteRowMixin, Base):
    __tablename__ = "site_application"

    application_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    contact_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mobile: Mapped[str | None] = mapped_column(String(32), nullable=True)
    mobile_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    wechat_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    industry_direction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lead_sync_status: Mapped[str] = mapped_column(String(16), nullable=False, default="not_synced")
    synced_to_lead_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_site_application_sync_due", "lead_sync_status", "synced_to_lead_at"),
        Index("ix_site_application_submitted", "submitted_at"),
        Index("ix_site_application_mobile_hash", "mobile_hash"),
    )


class SiteAppointment(SiteRowMixin, Base):
    __tablename__ = "site_appointment"

    appointment_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    visitor_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mobile: Mapped[str | None] = mapped_column(String(32), nullable=True)
    mobile_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    wechat_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    industry_direction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    visit_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_site_appointment_visit", "visit_at"),)


class SiteAttachment(Base):
    __tablename__ = "site_attachment"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    application_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("site_application.id", ondelete="CASCADE"), nullable=False
    )
    object_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_site_attachment_application", "application_id"),)


class SitePiiPurgeLog(Base):
    """One row per anonymisation, kept as the audit trail for data minimisation."""

    __tablename__ = "site_pii_purge_log"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    subject_type: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    subject_no: Mapped[str] = mapped_column(String(32), nullable=False)
    fields: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    reason: Mapped[str] = mapped_column(String(40), nullable=False)
    erasure_request_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    purged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_site_pii_purge_log_subject", "subject_type", "subject_id"),
        Index("ix_site_pii_purge_log_purged_at", "purged_at"),
    )


class SitePrivacyErasureRequest(Base):
    """A data-subject erasure request. Only the masked mobile and a keyed hash are stored."""

    __tablename__ = "site_privacy_erasure_request"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    request_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    mobile_masked: Mapped[str] = mapped_column(String(32), nullable=False)
    mobile_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    subject_refs: Mapped[list[dict]] = mapped_column(JSONB, nullable=False, default=list)
    member_scope: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    sms_verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_site_privacy_erasure_status", "status"),
        Index("ix_site_privacy_erasure_mobile_hash", "mobile_hash"),
    )
