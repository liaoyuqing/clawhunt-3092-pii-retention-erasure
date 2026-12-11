"""Retention rules for the site-side copy of application and appointment data."""
from __future__ import annotations

import calendar
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import SiteApplication, SiteAppointment
from app.pii import anonymizer
from app.pii.storage import ObjectStorage

ADVISORY_LOCK_KEY = 3092001
UNSYNCED_STATUSES = ("failed", "duplicate", "not_synced")


def minus_months(moment: datetime, months: int) -> datetime:
    """Calendar-aware month subtraction, so '12 months' does not drift by days."""
    year = moment.year + (moment.month - 1 - months) // 12
    month = (moment.month - 1 - months) % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


@dataclass
class PurgeReport:
    applications: int = 0
    appointments: int = 0
    attachments: int = 0
    skipped_locked: bool = False
    reasons: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "applications": self.applications,
            "appointments": self.appointments,
            "attachments": self.attachments,
            "skipped_locked": self.skipped_locked,
            "reasons": dict(sorted(self.reasons.items())),
        }


@dataclass(frozen=True)
class DueApplication:
    row: SiteApplication
    reason: str


def find_due_applications(session: Session, now: datetime, settings: Settings) -> list[DueApplication]:
    synced_cutoff = now - timedelta(days=settings.retention_synced_days)
    unsynced_cutoff = minus_months(now, settings.retention_months)

    synced = session.scalars(
        select(SiteApplication).where(
            SiteApplication.anonymized_at.is_(None),
            SiteApplication.deleted_at.is_(None),
            SiteApplication.lead_sync_status == "synced",
            SiteApplication.synced_to_lead_at.is_not(None),
            SiteApplication.synced_to_lead_at <= synced_cutoff,
        )
    ).all()
    stale = session.scalars(
        select(SiteApplication).where(
            SiteApplication.anonymized_at.is_(None),
            SiteApplication.deleted_at.is_(None),
            SiteApplication.lead_sync_status.in_(UNSYNCED_STATUSES),
            SiteApplication.submitted_at <= unsynced_cutoff,
        )
    ).all()

    due: dict[uuid.UUID, DueApplication] = {}
    for row in synced:
        due[row.id] = DueApplication(row, anonymizer.REASON_RETENTION_SYNCED)
    for row in stale:
        reason = (
            anonymizer.REASON_RETENTION_DUPLICATE
            if row.lead_sync_status == "duplicate"
            else anonymizer.REASON_RETENTION_UNSYNCED
        )
        due[row.id] = DueApplication(row, reason)
    return list(due.values())


def find_due_appointments(session: Session, now: datetime, settings: Settings) -> list[SiteAppointment]:
    cutoff = minus_months(now, settings.retention_months)
    return list(
        session.scalars(
            select(SiteAppointment).where(
                SiteAppointment.anonymized_at.is_(None),
                SiteAppointment.deleted_at.is_(None),
                SiteAppointment.visit_at <= cutoff,
            )
        ).all()
    )


def run_retention_purge(
    session: Session,
    storage: ObjectStorage,
    *,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> dict:
    """Anonymise every due site-side subject once and return a machine readable report.

    A transaction-level advisory lock makes a second concurrent run a no-op, which matters
    for a daily cron job that may overlap with a manual replay. The lock is released by the
    commit (or by a rollback when anything fails), so it can never leak back into the pool.
    """
    settings = settings or get_settings()
    moment = now or datetime.now(timezone.utc)
    report = PurgeReport()
    got_lock = bool(
        session.execute(text("select pg_try_advisory_xact_lock(:key)"), {"key": ADVISORY_LOCK_KEY}).scalar()
    )
    if not got_lock:
        report.skipped_locked = True
        return report.as_dict()

    for due in find_due_applications(session, moment, settings):
        outcome = anonymizer.anonymize_subject(
            session,
            storage,
            subject_type="application",
            subject_id=due.row.id,
            reason=due.reason,
            now=moment,
        )
        if not outcome.already_anonymized:
            report.applications += 1
            report.attachments += len(outcome.attachment_keys)
            report.reasons[due.reason] = report.reasons.get(due.reason, 0) + 1

    for row in find_due_appointments(session, moment, settings):
        outcome = anonymizer.anonymize_subject(
            session,
            storage,
            subject_type="appointment",
            subject_id=row.id,
            reason=anonymizer.REASON_RETENTION_APPOINTMENT,
            now=moment,
        )
        if not outcome.already_anonymized:
            report.appointments += 1
            report.reasons[anonymizer.REASON_RETENTION_APPOINTMENT] = (
                report.reasons.get(anonymizer.REASON_RETENTION_APPOINTMENT, 0) + 1
            )

    session.commit()
    return report.as_dict()
