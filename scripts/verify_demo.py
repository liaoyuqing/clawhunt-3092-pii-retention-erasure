"""Print the state of the demo rows after a purge run: identifiers kept, PII gone, log written."""
from __future__ import annotations

from sqlalchemy import select

import _bootstrap  # noqa: F401  (adds the repository root to sys.path)

from app.db import get_session_factory
from app.models import SiteApplication, SiteAppointment, SiteAttachment, SitePiiPurgeLog


def main() -> int:
    session = get_session_factory()()
    try:
        for row in session.scalars(select(SiteApplication).order_by(SiteApplication.application_no)).all():
            print(
                "application",
                row.application_no,
                "name=" + str(row.contact_name),
                "mobile=" + str(row.mobile),
                "wechat=" + str(row.wechat_id),
                "hash_len=" + str(len(row.mobile_hash or "")),
                "industry=" + str(row.industry_direction),
                "source=" + str(row.source),
                "anonymized_at=" + str(row.anonymized_at),
            )
        for row in session.scalars(select(SiteAppointment).order_by(SiteAppointment.appointment_no)).all():
            print(
                "appointment",
                row.appointment_no,
                "name=" + str(row.visitor_name),
                "mobile=" + str(row.mobile),
                "wechat=" + str(row.wechat_id),
                "anonymized_at=" + str(row.anonymized_at),
            )
        for row in session.scalars(select(SiteAttachment).order_by(SiteAttachment.object_key)).all():
            print("attachment", row.object_key, "deleted_at=" + str(row.deleted_at))
        for log in session.scalars(select(SitePiiPurgeLog).order_by(SitePiiPurgeLog.subject_no)).all():
            print(
                "purge_log",
                log.subject_type,
                log.subject_no,
                "reason=" + log.reason,
                "fields=" + ",".join(log.fields),
                "purged_at=" + log.purged_at.isoformat(),
            )
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
